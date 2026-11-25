"""Multi-turn regression tests (conversation memory + context-aware query rewriting), tests A-G of the task, in English, Hinglish and Arabic.

REAL: session memory (SQLite), follow-up detection and rewriting, the hybrid e5 + BM25 retriever over the KFS, the TF-IDF router, safety, guardrails, citation checks.
SCRIPTED: only the answer model (a stand-in for Groq that returns one cited sentence). So these tests prove WHAT IS SEARCHED AND RETRIEVED for each turn and that the
memory behaves; they do NOT prove the wording quality of live Groq answers.
"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from fab import config
from fab.api import create_app
from fab.assistant import Assistant, Settings, build_router
from fab.facts import build_rows
from fab.followup import looks_like_followup, resolve, turns_from_history
from fab.guardrails import FactIndex
from fab.localize import LanguageLLM
from fab.memory import MAX_CONTEXT_TURNS, SessionStore
from tests.test_app import ScriptedLLM

pytestmark = pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists()), reason="needs the PDF and the downloaded e5 model")

REPLY = "The Key Facts Statement states this. [1]"


class Spy:
    """Wraps the real retriever and records, per call, what was searched and what came back."""

    def __init__(self, real):
        self.real, self.log = real, []

    @property
    def units(self):
        return self.real.units

    def search(self, question, k=5, products=()):
        res = self.real.search(question, k, products)
        self.log.append(dict(query=question, products=list(products), chunks=[(e.chunk_id, e.page, e.text) for e in res.evidence]))
        return res


@pytest.fixture(scope="module")
def hybrid():
    from fab.retrieval_hybrid import build_hybrid
    return build_hybrid()


@pytest.fixture(scope="module")
def router():
    r, name, _ = build_router("tfidf")
    assert name == "tfidf"
    return r


@pytest.fixture(scope="module")
def facts():
    return build_rows()


def make(hybrid, router, facts, tmp_path, memory=None):
    spy, llm = Spy(hybrid), ScriptedLLM(REPLY)
    a = Assistant(router, spy, LanguageLLM(llm), FactIndex(facts), set(), Settings(router="tfidf", log_path=tmp_path / "log.jsonl"), "tfidf", "", "hybrid",
                  memory=memory or SessionStore(":memory:"))
    return a, spy, llm


class Chat:
    """One conversation: asks in order inside one session and remembers what each turn searched."""

    def __init__(self, a, spy, sid="session-0001-test"):
        self.a, self.spy, self.sid = a, spy, sid

    def ask(self, q):
        n = len(self.spy.log)
        d = self.a.ask(q, session_id=self.sid).to_dict()
        d["searched"] = self.spy.log[-1] if len(self.spy.log) > n else None            # None: nothing was searched (clarification / small talk)
        return d


def text_of(d):
    return " ".join(t for _c, _p, t in d["searched"]["chunks"]).lower()


def top_ids(d, n=3):
    return [c for c, _p, _t in d["searched"]["chunks"][:n]]


# ------------------------------------------------------------------ Test A: life insurance (English, Hinglish)
def test_A_life_insurance_topic_and_product_are_kept(hybrid, router, facts, tmp_path):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    d1 = c.ask("Is life insurance mandatory for every loan category?")
    d2 = c.ask("Aur P5 pe applicable hai kya?")
    d3 = c.ask("Why not?")
    for d in (d1, d2, d3):
        assert d["status"] == "ANSWERED"
    assert d1["searched"]["query"] == "Is life insurance mandatory for every loan category?"          # a standalone question is not rewritten
    for d, original in ((d2, "Aur P5 pe applicable hai kya?"), (d3, "Why not?")):
        q = d["searched"]["query"]
        assert q.startswith(original) and "life insurance" in q and "Fixed Deposit Loan" in q       # topic AND product (P5 spelled out) are in the search
        assert d["searched"]["products"] == ["P5"]                                                    # the router/retriever really filter on the product
        assert "insurance" in text_of(d)                                                              # the retrieved evidence is about life insurance
    assert "collateral" not in " ".join(top_ids(d3, 1))
    # the model was given the resolved question too, plus evidence: it can only answer from the KFS text
    assert "life insurance" in llm.calls[-1][1] and "Fixed Deposit Loan" in llm.calls[-1][1]


def test_A_arabic(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask("هل التأمين على الحياة إلزامي لكل فئة من القروض؟")
    d2 = c.ask("وماذا عن قرض الوديعة الثابتة؟")
    d3 = c.ask("لماذا لا؟")
    for d in (d2, d3):
        assert "Fixed Deposit Loan" in d["searched"]["query"] or "الوديعة الثابتة" in d["searched"]["query"]
        assert "insurance" in text_of(d)
        assert d["searched"]["products"] == ["P5"]
    assert d3["searched"]["query"].startswith("لماذا لا؟") and "[earlier question:" in d3["searched"]["query"]


# ------------------------------------------------------------------ Test B: early settlement
@pytest.mark.parametrize("qs", [
    ["What fees do I pay if I settle early?", "Kaha applicable hai ye?", "Acha kya hoga isme?", "Iska charge kitna hai?"],
    ["ما الرسوم التي أدفعها عند السداد المبكر؟", "أين ينطبق هذا؟", "ماذا سيحدث في هذا؟", "كم تبلغ رسوم هذا؟"],
], ids=["english-hinglish", "arabic"])
def test_B_every_follow_up_keeps_early_settlement(hybrid, router, facts, tmp_path, qs):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    first = c.ask(qs[0])
    assert "early settlement fee" in text_of(first)
    for q in qs[1:]:
        d = c.ask(q)
        assert d["status"] == "ANSWERED"
        assert d["searched"]["query"].startswith(q) and "[earlier question: " + qs[0] in d["searched"]["query"]
        assert "early settlement fee" in text_of(d)
        assert "early settlement fee" in " ".join(t for _c, _p, t in d["searched"]["chunks"][:2]).lower()       # it is a top result, not just somewhere in the list
    # "avoid retrieving unrelated fees": the follow-up query adds no other KFS fee topic of its own
    for q in qs[1:]:
        from fab.query import understand
        assert set(understand(q).concept_ids) <= {"fees_generic"}


# ------------------------------------------------------------------ Test C: eligibility
@pytest.mark.parametrize("q1,q2", [
    ("What is the minimum salary requirement?", "What about expatriates?"),
    ("Minimum salary kitni chahiye?", "Aur expatriates ke liye?"),
    ("ما الحد الأدنى للراتب المطلوب؟", "وماذا عن الوافدين؟"),
], ids=["en", "hinglish", "ar"])
def test_C_follow_up_is_resolved_against_the_eligibility_question(hybrid, router, facts, tmp_path, q1, q2):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask(q1)
    d = c.ask(q2)
    assert d["status"] == "ANSWERED" and d["searched"]["query"].startswith(q2) and q1 in d["searched"]["query"]
    assert "minimum salary" in text_of(d)


# ------------------------------------------------------------------ Test D: topic change
@pytest.mark.parametrize("q1,q2", [
    ("Is life insurance mandatory?", "What is the early settlement fee?"),
    ("Is life insurance mandatory?", "Early settlement fee kitni hai?"),
    ("هل التأمين على الحياة إلزامي؟", "كم رسوم السداد المبكر؟"),
], ids=["en", "hinglish", "ar"])
def test_D_a_new_topic_inherits_nothing(hybrid, router, facts, tmp_path, q1, q2):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask(q1)
    d = c.ask(q2)
    assert d["searched"]["query"] == q2                                   # not rewritten, no context attached
    tr = a.memory.trace(c.sid, 2)
    assert tr["followup_detection"]["is_followup"] is False and tr["conversation_context"]["used"] == [] and tr["query_was_rewritten"] is False
    assert "early settlement fee" in " ".join(t for _c, _p, t in d["searched"]["chunks"][:2]).lower()


def test_D_a_product_named_by_an_earlier_topic_does_not_leak_into_a_new_topic(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask("Is life insurance mandatory for the Fixed Deposit Loan?")
    d = c.ask("What is the early settlement fee?")
    assert d["searched"]["products"] == [] and "Fixed Deposit" not in d["searched"]["query"]


# ------------------------------------------------------------------ Test E: ambiguous follow-up
@pytest.mark.parametrize("q1,q2,marker", [
    ("What are the early settlement fee and the late payment fee?", "Iska charge kitna hai?", "Mujhe pakka nahi"),
    ("What are the early settlement fee and the late payment fee?", "Why is that?", "I am not sure which topic"),
    ("ما رسوم السداد المبكر ورسوم التأخر في السداد؟", "كم تبلغ رسوم هذا؟", "لست متأكداً"),
], ids=["hinglish", "en", "ar"])
def test_E_an_ambiguous_reference_gets_a_clarifying_question_not_a_guess(hybrid, router, facts, tmp_path, q1, q2, marker):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask(q1)
    searches, calls = len(spy.log), len(llm.calls)
    d = c.ask(q2)
    assert d["status"] == "CLARIFY" and marker in d["answer"] and d["citations"] == []
    assert len(spy.log) == searches and len(llm.calls) == calls          # nothing was searched and nothing was sent to the model
    assert "early settlement" in d["answer"] and "late payment" in d["answer"]         # it names the topics it is unsure between
    # answering the clarification with a real question works and is a fresh topic
    d2 = c.ask("early settlement fee")
    assert d2["status"] == "ANSWERED"


def test_E_the_same_follow_up_with_a_single_earlier_topic_is_not_ambiguous(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask("What is the early settlement fee?")
    assert c.ask("Why is that?")["status"] == "ANSWERED"


def test_E_a_follow_up_with_nothing_earlier_asks_which_topic(hybrid, router, facts, tmp_path):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    d = Chat(a, spy).ask("Why not?")
    assert d["status"] == "CLARIFY" and d["searched"] is None and llm.calls == []


# ------------------------------------------------------------------ Test F: session isolation
def test_F_two_sessions_never_share_context(hybrid, router, facts, tmp_path):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    s1, s2 = Chat(a, spy, "session-aaaa-0001"), Chat(a, spy, "session-bbbb-0002")
    s1.ask("Is life insurance mandatory for every loan category?")
    # session 2 has said nothing: the same follow-up has nothing to refer to, even though session 1 just discussed life insurance
    d = s2.ask("Aur P5 pe applicable hai kya?")
    assert d["status"] == "CLARIFY" and d["searched"] is None
    s2.ask("What is the minimum salary requirement?")
    d2 = s2.ask("Why not?")
    assert "minimum salary" in d2["searched"]["query"] and "insurance" not in d2["searched"]["query"].lower()
    d1 = s1.ask("Why not?")
    assert "insurance" in d1["searched"]["query"].lower() and "salary" not in d1["searched"]["query"].lower()
    # nothing of session 1 is in session 2's saved rows, and the other way round
    saved1 = (json.dumps(a.memory.messages("session-aaaa-0001")) + json.dumps(a.memory.trace("session-aaaa-0001"))).lower()
    saved2 = (json.dumps(a.memory.messages("session-bbbb-0002")) + json.dumps(a.memory.trace("session-bbbb-0002"))).lower()
    assert "minimum salary" not in saved1 and "life insurance" not in saved2
    assert a.memory.delete("session-aaaa-0001") and not a.memory.exists("session-aaaa-0001") and a.memory.exists("session-bbbb-0002")


# ------------------------------------------------------------------ Test G: persistence (page refresh and backend restart)
def test_G_the_conversation_survives_a_backend_restart_and_a_refresh(hybrid, router, facts, tmp_path):
    db = tmp_path / "sessions.db"
    a1, spy1, _ = make(hybrid, router, facts, tmp_path, SessionStore(db))
    c1 = Chat(a1, spy1, "session-persist-01")
    c1.ask("What fees do I pay if I settle early?")
    a1.memory.close()
    # a brand-new process: new store object on the same file, new assistant, new spy
    a2, spy2, _ = make(hybrid, router, facts, tmp_path, SessionStore(db))
    d = Chat(a2, spy2, "session-persist-01").ask("Iska charge kitna hai?")
    assert d["status"] == "ANSWERED" and "What fees do I pay if I settle early?" in d["searched"]["query"]
    assert "early settlement fee" in text_of(d)
    msgs = a2.memory.messages("session-persist-01")
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"] and msgs[0]["text"] == "What fees do I pay if I settle early?"


def test_G_api_a_refreshed_client_carries_on_with_only_the_session_id(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    with TestClient(create_app(a)) as client:
        sid = client.post("/api/sessions").json()["session_id"]
        r1 = client.post("/api/chat", json={"question": "What fees do I pay if I settle early?", "session_id": sid}).json()
        assert r1["session_id"] == sid and r1["turn"] == 1
        # "refresh": the client has no history any more, only the id
        r2 = client.post("/api/chat", json={"question": "Kaha applicable hai ye?", "session_id": sid}).json()
        assert r2["status"] == "ANSWERED" and r2["turn"] == 2 and "settle early" in spy.log[-1]["query"].lower()
        saved = client.get(f"/api/sessions/{sid}").json()
        assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "user", "assistant"]
        # starting a new conversation = a new id with no memory
        sid2 = client.post("/api/sessions").json()["session_id"]
        assert sid2 != sid and client.get(f"/api/sessions/{sid2}").json()["messages"] == []
        assert client.post("/api/chat", json={"question": "Kaha applicable hai ye?", "session_id": sid2}).json()["status"] == "CLARIFY"
        assert client.delete(f"/api/sessions/{sid2}").json() == {"deleted": True} and client.get(f"/api/sessions/{sid2}").status_code == 404
        assert client.post("/api/chat", json={"question": "What is the fee?", "session_id": "bad id!"}).status_code == 400


def test_old_clients_without_a_session_id_still_work_with_history(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    d = a.ask("Why not?", None, [dict(role="user", text="Is life insurance mandatory?")]).to_dict()
    assert d["status"] == "ANSWERED" and "life insurance" in spy.log[-1]["query"].lower() and d["session_id"] is None


# ------------------------------------------------------------------ memory rules
def test_an_earlier_assistant_answer_is_never_context_or_evidence(hybrid, router, facts, tmp_path):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    a.memory.record_turn("session-poison-001", question="What is the early settlement fee?", lang="en", kind="standalone", concept_ids=["early_settlement"], products=[],
                         answer="POISONED ANSWER: the fee is AED 1 [1]", status="ANSWERED", citations=[], evidence=[], trace={})
    d = Chat(a, spy, "session-poison-001").ask("Iska charge kitna hai?")
    assert "POISONED" not in d["searched"]["query"] and "POISONED" not in llm.calls[-1][0] + llm.calls[-1][1]
    assert not any("POISONED" in t for _c, _p, t in d["searched"]["chunks"])
    assert "POISONED" not in json.dumps(a.memory.context("session-poison-001").turns[0].to_dict())


def test_user_questions_answers_and_evidence_are_stored_separately(hybrid, router, facts, tmp_path):
    db = tmp_path / "s.db"
    a, spy, _ = make(hybrid, router, facts, tmp_path, SessionStore(db))
    d = Chat(a, spy, "session-tables-001").ask("What is the early settlement fee?")
    con = sqlite3.connect(db)
    assert con.execute("SELECT text FROM user_questions").fetchall() == [("What is the early settlement fee?",)]
    assert con.execute("SELECT text, status FROM assistant_responses").fetchone()[1] == "ANSWERED"
    rows = con.execute("SELECT n, chunk_id, page, text FROM evidence ORDER BY n").fetchall()
    assert len(rows) == len(d["searched"]["chunks"]) and any("Early settlement fee" in r[3] for r in rows)
    assert "Early settlement fee" not in con.execute("SELECT text FROM user_questions").fetchone()[0].replace("early settlement fee", "")


def test_the_last_ten_turns_are_kept_and_older_topics_are_summarised(hybrid, router, facts, tmp_path):
    m = SessionStore(":memory:")
    topics = ["processing fee", "late payment fee", "early settlement fee", "life insurance", "minimum salary", "loan period", "interest rate", "grace period",
              "cancellation", "deferral fee", "rescheduling fee", "collateral"]
    for t in topics:
        m.record_turn("session-window-001", question=f"What is the {t}?", lang="en", kind="standalone", concept_ids=[], products=[], answer="x", status="ANSWERED",
                      citations=[], evidence=[], trace={})
    ctx = m.context("session-window-001")
    assert len(ctx.turns) == MAX_CONTEXT_TURNS == 10 and ctx.total_turns == 12
    assert [t.text for t in ctx.turns][0] == "What is the early settlement fee?" and ctx.turns[-1].text == "What is the collateral?"
    assert [t["text"] for t in ctx.summary_topics] == ["What is the processing fee?", "What is the late payment fee?"]
    assert len(m.messages("session-window-001")) == 24                              # nothing is deleted: the whole conversation can still be shown


def test_small_talk_safety_and_refusals_are_not_topic_context(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask("What is the early settlement fee?")
    assert c.ask("thanks")["status"] == "SMALLTALK"
    assert c.ask("my card is lost")["status"] == "SAFETY"
    d = c.ask("Iska charge kitna hai?")
    assert "early settlement fee" in d["searched"]["query"].lower()


def test_safety_is_still_checked_first_inside_a_conversation(hybrid, router, facts, tmp_path):
    a, spy, llm = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy)
    c.ask("What is the early settlement fee?")
    n = len(llm.calls)
    assert c.ask("mera card kho gaya hai")["status"] == "SAFETY" and len(llm.calls) == n


# ------------------------------------------------------------------ debugging and observability
def test_trace_has_everything_needed_to_debug_a_turn(hybrid, router, facts, tmp_path):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    c = Chat(a, spy, "session-trace-0001")
    c.ask("What fees do I pay if I settle early?")
    c.ask("Aur P5 pe applicable hai kya?")
    t = a.memory.trace("session-trace-0001", 2)
    assert t["session_id"] == "session-trace-0001" and t["original_question"] == "Aur P5 pe applicable hai kya?"
    assert t["conversation_context"]["used"][0]["text"] == "What fees do I pay if I settle early?"
    fd = t["followup_detection"]
    assert fd["is_followup"] and fd["decision"] == "followup_resolved" and 0 < fd["confidence"] <= 1 and fd["products"] == ["P5"]
    assert t["rewritten_query"].startswith("Aur P5 pe applicable hai kya?") and "Fixed Deposit Loan" in t["rewritten_query"]
    assert t["retrieved_chunks"] and {"chunk_id", "page", "text"} <= set(t["retrieved_chunks"][0])
    assert t["final_answer"] and t["status"] == "ANSWERED" and t["turn"] == 2


def test_the_trace_endpoint_is_off_without_a_token_and_the_public_answer_hides_internals(hybrid, router, facts, tmp_path, monkeypatch):
    a, spy, _ = make(hybrid, router, facts, tmp_path)
    with TestClient(create_app(a)) as client:
        sid = client.post("/api/sessions").json()["session_id"]
        body = client.post("/api/chat", json={"question": "What is the early settlement fee?", "session_id": sid}).json()
        assert not ({"rewritten_query", "followup_detection", "trace", "conversation_context", "retrieved_chunks"} & set(body))
        monkeypatch.delenv("FAB_DEBUG_TOKEN", raising=False)
        assert client.get(f"/api/debug/sessions/{sid}/trace").status_code == 404
        assert client.get(f"/api/debug/sessions/{sid}/trace", headers={"X-Debug-Token": "anything"}).status_code == 404
        monkeypatch.setenv("FAB_DEBUG_TOKEN", "s3cret-debug")
        assert client.get(f"/api/debug/sessions/{sid}/trace").status_code == 404
        assert client.get(f"/api/debug/sessions/{sid}/trace", headers={"X-Debug-Token": "wrong"}).status_code == 404
        ok = client.get(f"/api/debug/sessions/{sid}/trace", headers={"X-Debug-Token": "s3cret-debug"}).json()
        assert ok["trace"][0]["original_question"] == "What is the early settlement fee?"


# ------------------------------------------------------------------ the detector itself (no retrieval needed)
@pytest.mark.parametrize("q", ["Aur P5 pe applicable hai kya?", "Kaha applicable hai ye?", "Acha kya hoga isme?", "Iska charge kitna hai?", "What about expatriates?", "Why not?",
                               "Kyun nahi?", "وماذا عن الوافدين؟", "لماذا لا؟", "أين ينطبق هذا؟", "tell me more", "Expatriates?", "P5 ke liye?"])
def test_incomplete_questions_are_detected_as_follow_ups(q):
    assert looks_like_followup(q)[0], q


@pytest.mark.parametrize("q", ["Is life insurance mandatory for every loan category?", "What is the early settlement fee?", "What is the minimum salary requirement?",
                               "Late payment fee kitni hai?", "What is the minimum age to apply?", "Is the Fixed Deposit Loan available to expats?", "Is VAT charged?",
                               "ما الحد الأدنى للراتب المطلوب؟"])
def test_complete_questions_are_not_follow_ups(q):
    assert not looks_like_followup(q)[0], q


def test_the_rewrite_only_copies_what_the_customer_typed_and_never_adds_a_product_or_fee():
    prior = turns_from_history([dict(role="user", text="What is the early settlement fee?")])
    r = resolve("Why not?", prior)
    assert r.products == [] and "product:" not in r.rewritten and r.rewritten.startswith("Why not?") and "early settlement fee" in r.rewritten
    r2 = resolve("Aur P5 pe applicable hai kya?", prior)
    assert r2.products == ["P5"] and "Fixed Deposit Loan (P5)" in r2.rewritten
    # a P-code in a standalone question is only spelled out, nothing else is added
    r3 = resolve("What is the early settlement fee for P5?", prior)
    assert not r3.is_followup and r3.rewritten == "What is the early settlement fee for P5?  [product: Fixed Deposit Loan (P5)]"
