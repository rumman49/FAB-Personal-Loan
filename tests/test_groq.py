"""The Groq provider adapter, tested against a MOCK server (tests/mockgroq.py).

IMPORTANT: every test here except the last one uses a fake server. They prove how OUR code reacts to successes and failures. They do NOT prove
that the live Groq service accepts our requests. The one live test is skipped unless FAB_LIVE_GROQ=1 and a real key is configured, and it has
NOT been run (no key was available when this was written).
"""
import os

import pytest

from fab import llm
from fab.llm import GroqLLM, LLMError, LLMNotConfigured, LLMRateLimited, LLMTimeout
from tests.mockgroq import MockGroq

USER = "Question: What is the fee?\n\nEvidence:\n[1] (KFS page 5) Fee: AED 105"
SECRET = "gsk_TESTKEY_not_a_real_key_0123456789"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_BASE_URL", raising=False)
    monkeypatch.setattr(llm, "load_env", lambda path=None: None)       # never read the real .env in tests


def make(mock, **kw):
    return GroqLLM(base_url=mock.url, api_key=kw.pop("api_key", SECRET), **kw)


def test_success_sends_the_right_request_and_returns_the_reply():
    with MockGroq(content="  The fee is AED 105. [1]  ") as m:
        out = make(m, model="some-model").generate("SYSTEM", USER)
    assert out == "The fee is AED 105. [1]"
    call = m.calls[0]
    assert call["path"].endswith("/chat/completions")
    assert call["auth"] == f"Bearer {SECRET}" and call["agent"] == "fab-kfs-assistant"
    body = call["body"]
    assert body["model"] == "some-model" and body["temperature"] == 0 and 0 < body["max_tokens"] <= 2000
    assert [x["role"] for x in body["messages"]] == ["system", "user"] and body["messages"][1]["content"] == USER


def test_default_model_is_documented_and_can_be_overridden(monkeypatch):
    assert GroqLLM(api_key="k").model == llm.DEFAULT_MODEL
    monkeypatch.setenv("FAB_GROQ_MODEL", "other/model")
    assert GroqLLM(api_key="k").model == "other/model"


def test_missing_key_fails_clearly_and_sends_nothing():
    with MockGroq() as m:
        g = GroqLLM(base_url=m.url)
        assert not g.configured()
        with pytest.raises(LLMNotConfigured, match="GROQ_API_KEY"):
            g.generate("S", USER)
    assert m.calls == []


def test_key_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", SECRET)
    with MockGroq() as m:
        assert GroqLLM(base_url=m.url).generate("S", USER) == "ok [1]"
    assert m.calls[0]["auth"] == f"Bearer {SECRET}"


def test_no_question_is_ever_sent_without_evidence():
    with MockGroq() as m:
        with pytest.raises(LLMError, match="without retrieved evidence"):
            make(m).generate("S", "Question: What is the fee?")
    assert m.calls == []


def test_the_key_never_appears_in_replies_or_errors():
    with MockGroq(content=f"echo {SECRET} [1]") as m:
        assert SECRET not in make(m).generate("S", USER)
    with MockGroq(status=401) as m:
        with pytest.raises(LLMError) as e:
            make(m).generate("S", USER)
    assert SECRET not in str(e.value) and "rejected" in str(e.value)


def test_rate_limit_is_typed_and_carries_retry_after():
    with MockGroq(status=429, headers={"Retry-After": "30"}) as m:          # longer than the retry limit: no waiting, no second call
        with pytest.raises(LLMRateLimited) as e:
            make(m).generate("S", USER)
    assert e.value.retry_after == 30.0 and e.value.reason == "rate_limited" and len(m.calls) == 1


def test_a_short_rate_limit_is_retried_once_and_can_succeed(monkeypatch):
    slept = []
    monkeypatch.setattr(llm.time, "sleep", lambda s: slept.append(s))
    with MockGroq(status=429, headers={"Retry-After": "3"}) as m:
        orig = m.server.RequestHandlerClass.do_POST
        def flaky(self):                                                    # first call 429, second call fine
            if len(m.calls) >= 1:
                m.status = 200
            orig(self)
        m.server.RequestHandlerClass.do_POST = flaky
        assert make(m).generate("S", USER) == "ok [1]"
    assert slept == [3.0] and len(m.calls) == 2


def test_a_persistent_short_rate_limit_is_retried_only_once(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    with MockGroq(status=429, headers={"Retry-After": "1"}) as m:
        with pytest.raises(LLMRateLimited):
            make(m).generate("S", USER)
    assert len(m.calls) == 2


def test_server_error_is_a_clean_llm_error():
    with MockGroq(status=500) as m:
        with pytest.raises(LLMError, match="HTTP 500"):
            make(m).generate("S", USER)


def test_timeout_is_typed_and_quick():
    with MockGroq(delay=1.5) as m:
        with pytest.raises(LLMTimeout) as e:
            make(m, timeout_s=0.3).generate("S", USER)
    assert e.value.reason == "timeout"


def test_unreachable_server_is_a_clean_llm_error():
    with pytest.raises(LLMError, match="could not reach"):
        GroqLLM(base_url="http://127.0.0.1:1/openai/v1", api_key=SECRET, timeout_s=3).generate("S", USER)


@pytest.mark.parametrize("raw", [b"not json", b"{}", b'{"choices": []}', b'{"choices": [{"message": {}}]}'])
def test_malformed_replies_are_clean_llm_errors(raw):
    with MockGroq(raw=raw) as m:
        with pytest.raises(LLMError):
            make(m).generate("S", USER)


def test_empty_and_truncated_replies_are_refused():
    with MockGroq(content="   ") as m:
        with pytest.raises(LLMError, match="empty"):
            make(m).generate("S", USER)
    with MockGroq(content="half an ans", finish_reason="length") as m:
        with pytest.raises(LLMError, match="cut off"):
            make(m).generate("S", USER)


@pytest.mark.parametrize("url", ["http://api.groq.com/openai/v1", "https://evil.example.com/v1", "http://192.168.0.5:8000/v1", "https://api.groq.com.evil.com/v1"])
def test_only_groq_over_https_or_loopback_is_allowed(url):
    with pytest.raises(ValueError):
        GroqLLM(base_url=url, api_key="k")


def test_the_real_groq_address_is_accepted_without_calling_it():
    assert GroqLLM(api_key="k").base_url == "https://api.groq.com/openai/v1"


def test_list_models_parses_the_mock_reply():
    with MockGroq() as m:
        assert make(m).list_models() == ["model-a", "model-b"]
    assert m.calls[0]["auth"] == f"Bearer {SECRET}"


def test_load_env_reads_the_file_but_never_overrides_the_environment(tmp_path, monkeypatch):
    monkeypatch.undo()                                                  # use the real load_env for this test
    f = tmp_path / ".env"
    f.write_text("# comment\nGROQ_API_KEY=\nOTHER_VAR_X=value1\nFAB_TEST_KEEP=from_file\n", encoding="utf-8")
    monkeypatch.setenv("FAB_TEST_KEEP", "from_env")
    monkeypatch.delenv("OTHER_VAR_X", raising=False)
    llm.load_env(f)
    assert os.environ["OTHER_VAR_X"] == "value1" and os.environ["FAB_TEST_KEEP"] == "from_env"
    assert "GROQ_API_KEY" not in os.environ or os.environ["GROQ_API_KEY"] != ""    # an empty value in the file is ignored
    monkeypatch.delenv("OTHER_VAR_X", raising=False)


@pytest.mark.skipif(not (os.environ.get("FAB_LIVE_GROQ") == "1"), reason="LIVE test: set FAB_LIVE_GROQ=1 and configure GROQ_API_KEY. NOT RUN so far.")
def test_LIVE_groq_answers_a_harmless_question(monkeypatch):
    monkeypatch.undo()                      # the autouse fixture hides the real .env from the mock tests; this test needs it
    llm.load_env()
    g = GroqLLM()
    if not g.configured():
        pytest.skip("no GROQ_API_KEY")
    out = g.generate("Answer only from the evidence. Cite it as [1]. Reply in one short sentence.",
                     "Question: What colour is the sky in this test?\n\nEvidence:\n[1] (KFS page 1) The sky colour in this test is blue.")
    assert "blue" in out.lower()
