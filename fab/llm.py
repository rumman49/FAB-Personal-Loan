"""The answer model: Groq's API (owner decision 2026-11-25; replaces the earlier local-Ollama plan).

What leaves this machine, and only this: the customer's question, the retrieved KFS evidence text and the system rules, sent over HTTPS to
api.groq.com. Nothing else (no logs, no customer records, no fact table). The adapter refuses to send a request that has no evidence block, so
a question can never be sent to Groq without retrieved context.

Safety properties (all unit-tested with a MOCK server; see tests/test_groq.py. A mock test is NOT a live Groq test):
  * the key comes only from the environment (GROQ_API_KEY) or the git-ignored .env file; it is never logged, printed or put in an error message
  * only https://api.groq.com/... is allowed (plus a 127.0.0.1 address, so tests can use a fake server)
  * short time-out, capped answer length, temperature 0
  * a truncated reply (finish_reason "length"), an empty reply, a rate limit, a time-out or any provider error raises a typed LLMError;
    the pipeline turns every one of them into a safe fallback, never a half answer
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from . import config

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
# Chosen from the ids Groq's own /models endpoint listed on 2026-11-24 (openai/gpt-oss-20b, openai/gpt-oss-120b, qwen/qwen3.8-27b, ...); a real test
# call to the two gpt-oss models worked then. Re-check any time with:  python -m fab.cli models   (needs the key). Override with FAB_GROQ_MODEL.
DEFAULT_MODEL = "openai/gpt-oss-120b"
MAX_RETRY_WAIT_S = 10.0      # one retry, and only when the provider asks for at most this many seconds


class LLMError(Exception):
    reason = "provider_error"


class LLMNotConfigured(LLMError):
    reason = "not_configured"


class LLMTimeout(LLMError):
    reason = "timeout"


class LLMRateLimited(LLMError):
    reason = "rate_limited"

    def __init__(self, msg: str, retry_after: float | None = None):
        super().__init__(msg)
        self.retry_after = retry_after


class LLM(Protocol):
    name: str

    def generate(self, system: str, user: str) -> str: ...


def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines from the project's git-ignored .env into the environment (real environment variables win). Values are never printed."""
    path = path or (config.ROOT / ".env")
    try:
        for ln in path.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                if v.strip().strip('"').strip("'"):
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


def _check_base_url(url: str) -> str:
    u = urlparse(url)
    if (u.scheme, u.hostname) == ("https", "api.groq.com") or (u.scheme == "http" and u.hostname == "127.0.0.1"):
        return url.rstrip("/")
    raise ValueError("The LLM address must be https://api.groq.com/... (or http://127.0.0.1 for tests)")


class GroqLLM:
    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None,
                 max_tokens: int = 2000, timeout_s: float = 30.0):
        # max_tokens is a CEILING, not the answer length: some Groq models spend part of it on hidden reasoning. The real length limits are the
        # 120-word rule in the prompt and the 150-word guardrail. NOT verified against the live service (no key yet).
        self.model = model or os.environ.get("FAB_GROQ_MODEL") or DEFAULT_MODEL
        self.name = f"groq:{self.model}"
        self.base_url = _check_base_url(base_url or os.environ.get("GROQ_BASE_URL") or GROQ_BASE_URL)
        self._api_key = api_key
        self.max_tokens, self.timeout_s = max_tokens, timeout_s

    # -- key handling ---------------------------------------------------------------------------
    def _key(self) -> str:
        if not self._api_key:
            load_env()
            self._api_key = os.environ.get("GROQ_API_KEY", "")
        if not self._api_key:
            raise LLMNotConfigured("GROQ_API_KEY is not set (put it in the environment or in the git-ignored .env file)")
        return self._api_key

    def configured(self) -> bool:
        try:
            self._key()
            return True
        except LLMNotConfigured:
            return False

    def _scrub(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    # -- calls ----------------------------------------------------------------------------------
    def request_body(self, system: str, user: str) -> dict:
        # temperature 0 alone did not make the live model repeat itself (the same question was answered 2 times in 5 and handed over 3 times in 5),
        # so a fixed seed is sent too. Providers treat a seed as best effort: it reduces, but does not remove, run-to-run differences.
        body = {"model": self.model, "temperature": 0, "seed": int(os.environ.get("FAB_GROQ_SEED", "7")), "max_tokens": self.max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if "gpt-oss" in self.model:
            # Hidden reasoning shares max_tokens with the answer: a longer, structured answer was cut off with an EMPTY reply. Low effort leaves room
            # for the answer and uses fewer tokens per request (the free tier limits tokens per minute).
            body["reasoning_effort"] = "low"
        return body

    def _open(self, req: urllib.request.Request) -> dict:
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310  (host checked in _check_base_url)
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            code = e.code
            if code == 429:
                ra = e.headers.get("Retry-After") if e.headers else None
                raise LLMRateLimited("rate limited by the provider", float(ra) if ra and ra.replace(".", "", 1).isdigit() else None) from None
            if code in (401, 403):
                raise LLMError("the provider rejected the API key") from None
            raise LLMError(f"provider returned HTTP {code}") from None
        except (socket.timeout, TimeoutError):
            raise LLMTimeout(f"no reply within {self.timeout_s:g} s") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise LLMTimeout(f"no reply within {self.timeout_s:g} s") from None
            raise LLMError("could not reach the provider") from None
        except (ValueError, OSError):
            raise LLMError("unreadable reply from the provider") from None

    def generate(self, system: str, user: str) -> str:
        if "Evidence:" not in user:
            raise LLMError("refusing to send a question without retrieved evidence")
        key = self._key()
        req = urllib.request.Request(self.base_url + "/chat/completions", json.dumps(self.request_body(system, user)).encode(),
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": "fab-kfs-assistant"})
        try:
            data = self._open(req)
        except LLMRateLimited as e:
            # Free-tier limits are real (seen live on 2026-11-25 after about 10 quick calls). Wait once, only if Groq says the wait is short.
            if e.retry_after is None or e.retry_after > MAX_RETRY_WAIT_S:
                raise
            time.sleep(e.retry_after)
            data = self._open(req)
        try:
            choice = data["choices"][0]
            text = (choice["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError):
            raise LLMError("unexpected reply format from the provider") from None
        if choice.get("finish_reason") == "length":
            raise LLMError("the reply was cut off at the length limit")
        if not text:
            raise LLMError("the provider returned an empty reply")
        return self._scrub(text)

    def list_models(self) -> list[str]:
        req = urllib.request.Request(self.base_url + "/models", headers={"Authorization": f"Bearer {self._key()}", "User-Agent": "fab-kfs-assistant"})
        return sorted(m["id"] for m in self._open(req).get("data", []))
