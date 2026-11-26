"""OpenAI-compatible API so Open WebUI (or any OpenAI client) can use the assistant later. See docs/openai-compatible-api.md and ADR-0005.

  GET  /v1/models              the models: "fab-kfs" (the built-in KFS) and "fab-documents" (the uploaded documents)
  POST /v1/chat/completions    chat completion, JSON or server-sent events (stream: true)

What a request does: the LAST user message is the question; earlier user/assistant turns are passed as conversation context only (a follow-up can be understood);
client "system" messages are ignored on purpose (safety rules and prompts must not be overridable from outside). Every answer goes through the same safety rules,
retrieval, guardrails and citation checks as /api/chat. Because an answer is checked as a whole before release, streaming sends the FINISHED, checked answer in
pieces; model tokens are never streamed unchecked.

Extra (optional, ignored by standard clients): `document_ids`, `version`, `effective_on` in the request; `x_fab` in the response (status, refusal reason, citations,
evidence map, notice). Authentication: if FAB_API_KEY is set, `Authorization: Bearer <key>` is required. Errors use the OpenAI error shape.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import time
import uuid
from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from .library import BUILTIN_ID, LibraryError

MODELS = {
    "fab-kfs": "FAB Personal Loan Key Facts Statement (built in)",
    "fab-documents": "Uploaded documents (all searchable documents, or the ones named in document_ids)",
}
MAX_HISTORY_TURNS = 6
TASK_PROMPT = re.compile(r"^\s*###\s*Task\s*:", re.IGNORECASE)          # Open WebUI helper prompts (titles, tags): not customer questions
TASK_REPLY = "This assistant answers questions about its loaded documents. It cannot do that task."


class Message(BaseModel):
    model_config = ConfigDict(extra="allow")
    role: str
    content: str | list | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="allow")             # standard clients send temperature, max_tokens, user, ...: accepted and ignored
    model: str = "fab-kfs"
    messages: list[Message]
    stream: bool = False
    document_ids: list[str] | None = None
    version: str | None = None
    effective_on: str | None = None


def _error(status: int, message: str, code: str, typ: str = "invalid_request_error", param: str | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content=dict(error=dict(message=message, type=typ, param=param, code=code)))


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict) and p.get("type") in (None, "text"))
    return ""


def _pieces(text: str, size: int = 30) -> list[str]:
    """Split the finished answer into small pieces at spaces (newlines are kept) for the event stream."""
    out, cur = [], ""
    for tok in re.findall(r"\S+\s*|\s+", text):
        if cur and len(cur) + len(tok) > size:
            out.append(cur)
            cur = ""
        cur += tok
    if cur:
        out.append(cur)
    return out


def build_openai_router(get_assistant: Callable[[], object]) -> APIRouter:
    r = APIRouter(prefix="/v1", tags=["openai-compatible"])

    def authorised(request: Request) -> JSONResponse | None:
        key = os.environ.get("FAB_API_KEY", "")
        if not key:
            return None
        got = request.headers.get("authorization", "")
        if got.lower().startswith("bearer ") and hmac.compare_digest(got[7:].strip().encode(), key.encode()):
            return None
        return _error(401, "A valid API key is required (Authorization: Bearer <key>).", "invalid_api_key", "authentication_error")

    @r.get("/models")
    def list_models(request: Request):
        if (bad := authorised(request)) is not None:
            return bad
        now = int(time.time())
        return dict(object="list", data=[dict(id=k, object="model", created=now, owned_by="fab-assistant", description=v) for k, v in MODELS.items()])

    @r.post("/chat/completions")
    def chat_completions(req: ChatRequest, request: Request):
        if (bad := authorised(request)) is not None:
            return bad
        if req.model not in MODELS:
            return _error(404, f"The model '{req.model}' does not exist. Use one of: {', '.join(MODELS)}.", "model_not_found", param="model")
        turns = [(m.role, _text(m.content).strip()) for m in req.messages if m.role in ("user", "assistant") and _text(m.content).strip()]
        if not turns or turns[-1][0] != "user":
            return _error(400, "The last message must be a user message with the question.", "invalid_messages", param="messages")
        question = turns[-1][1]
        completion_id, created = f"chatcmpl-{uuid.uuid4().hex[:24]}", int(time.time())
        x_fab: dict = {}
        if TASK_PROMPT.match(question):                      # a client helper task, not a customer question: no retrieval, no model call, nothing logged as a question
            text, x_fab = TASK_REPLY, dict(status="TASK_IGNORED")
        else:
            try:
                assistant = get_assistant()
            except Exception as e:  # noqa: BLE001
                detail = getattr(e, "detail", None)
                return _error(503, (detail or {}).get("message", "The assistant is not ready yet.") if isinstance(detail, dict) else "The assistant is not ready yet.", "assistant_not_ready", "server_error")
            ids = list(dict.fromkeys(req.document_ids or []))
            if req.model == "fab-kfs":
                if ids:
                    return _error(400, "document_ids can only be used with the model 'fab-documents'.", "invalid_request", param="document_ids")
                ids = []
            elif not ids:
                lib = getattr(assistant, "library", None)
                ids = [d["document_id"] for d in (lib.list() if lib else []) if d.get("searchable") and not d.get("builtin")]
                if not ids:
                    return _error(400, "There are no searchable uploaded documents yet. Upload one first, or use the model 'fab-kfs'.", "no_documents")
            history = [dict(role=role, text=t[:600]) for role, t in turns[:-1]][-MAX_HISTORY_TURNS:]
            try:
                ans = assistant.ask(question, ids or None, history or None, version=req.version, effective_on=req.effective_on)
            except ValueError as e:
                return _error(400, str(e), "invalid_question", param="messages")
            except LibraryError as e:
                return _error(e.status, e.message, e.code, "invalid_request_error" if e.status < 500 else "server_error")
            except Exception:  # noqa: BLE001
                return _error(500, "Something went wrong while answering. The question was not answered.", "internal_error", "server_error")
            d = ans.to_dict()
            text = d["answer"] + (f"\n\n*{d['notice']}*" if d.get("notice") else "")
            x_fab = dict(status=d["status"], refusal_reason=d["refusal_reason"], citations=d["citations"], evidence=d.get("evidence", []), notice=d.get("notice") or None,
                         facts_status=d["facts_status"], seconds=d["seconds"], scope=d.get("scope"))
        usage = dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)          # not counted here (documented)
        if not req.stream:
            return dict(id=completion_id, object="chat.completion", created=created, model=req.model,
                        choices=[dict(index=0, message=dict(role="assistant", content=text), finish_reason="stop")], usage=usage, x_fab=x_fab)

        def events():
            def chunk(delta: dict, finish=None, extra: dict | None = None) -> str:
                body = dict(id=completion_id, object="chat.completion.chunk", created=created, model=req.model, choices=[dict(index=0, delta=delta, finish_reason=finish)])
                if extra:
                    body.update(extra)
                return f"data: {json.dumps(body, ensure_ascii=False)}\n\n"
            yield chunk(dict(role="assistant", content=""))
            for piece in _pieces(text):
                yield chunk(dict(content=piece))
            yield chunk({}, "stop", dict(x_fab=x_fab))
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return r


__all__ = ["build_openai_router", "MODELS", "BUILTIN_ID"]
