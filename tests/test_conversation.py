"""Chatbot behaviour: follow-ups use the earlier question, the conversation's language is kept (Roman letters stay Roman), greetings/thanks/"which topic?" are
answered by the assistant itself, and safety still comes first. No model download: a stub retriever and a scripted answer model."""
import pytest
from fastapi.testclient import TestClient

from fab.api import create_app
from fab.assistant import Assistant, Settings
from fab.conversation import MAX_HISTORY_TURNS, MAX_TURN_CHARS, clean_history, conversation_language, prepare
from fab.facts import build_rows
from fab.guardrails import FactIndex
from fab.language import FORCE_LANG, detect
from fab.localize import LanguageLLM
from fab.pipeline import ProductNameRouter
from fab.retrieval import Evidence, RetrievalResult
from tests.test_app import ScriptedLLM

# the conversation from the owner's screenshots
Q1 = "What is the maximum loan amount?"
A1 = "The maximum loan amount varies by product: ... [1]"
HIST = [dict(role="user", text=Q1), dict(role="assistant", text=A1)]
HIST2 = HIST + [dict(role="user", text="kya hai ye"), dict(role="assistant", text="Yeh Key Facts Statement mein nahi bataya gaya hai.")]


# ------------------------------------------------------------------ language
def test_more_hinglish_spellings_are_recognised():
    for q in ["iske bare mai btao", "mujhe iska detail batao", "uske baare mein samjhao", "kya hai ye"]:
        assert detect(q) == "hinglish", q


@pytest.mark.parametrize("q,expected", [("iske bare mai btao", "hinglish"), ("tell me more", "en"), ("What is the processing fee?", "en"), ("Is VAT charged?", "en"), ("मुझे बताओ", "hi")])
def test_conversation_language_inherits_only_for_messages_that_do_not_look_english(q, expected):
    assert conversation_language(q, ["kya hai ye", Q1]) == expected


def test_an_english_question_stays_english_even_after_hinglish_turns():
    assert prepare("What is the processing fee?", HIST2).lang == "en"


# ------------------------------------------------------------------ follow-ups
def test_the_owners_two_follow_ups_are_tied_to_the_earlier_question():
    p = prepare("kya hai ye", HIST)
    assert p.followup and p.kind is None and p.lang == "hinglish" and p.topic == Q1 and p.pipeline_question.startswith("kya hai ye") and Q1 in p.pipeline_question
    p2 = prepare("iske bare mai btao", HIST2)
    assert p2.followup and p2.topic == Q1 and p2.lang == "hinglish"                       # skips the earlier follow-up and finds the real topic


@pytest.mark.parametrize("q", ["tell me more", "explain this", "इसके बारे में बताओ", "المزيد عن هذا", "iske baare mein aur batao", "what about that?"])
def test_follow_up_cues_in_every_language(q):
    assert prepare(q, HIST).followup


@pytest.mark.parametrize("q", ["What is the processing fee?", "Late payment fee kitni hai?", "Fixed Deposit Loan ka maximum loan amount kitna hai?", "Is VAT charged?", "How long is the loan period for the Rental Assignment Loan?"])
def test_a_complete_question_is_never_treated_as_a_follow_up(q):
    p = prepare(q, HIST)
    assert not p.followup and p.pipeline_question == q


def test_a_follow_up_with_nothing_to_refer_to_asks_which_topic_in_the_customers_language():
    for q, marker in [("kya hai ye", "kis topic"), ("tell me more", "Which topic"), ("इसके बारे में बताओ", "किस विषय")]:
        p = prepare(q, [])
        assert p.kind == "clarify" and marker in p.reply


def test_only_what_the_customer_typed_is_used_as_context_never_an_earlier_answer():
    p = prepare("iske bare mai btao", [dict(role="user", text=Q1), dict(role="assistant", text="SECRET WRONG ANSWER")])
    assert "SECRET WRONG ANSWER" not in p.pipeline_question


def test_history_is_trimmed_and_cleaned():
    h = [dict(role="user", text=f"q{i}") for i in range(20)] + [dict(role="system", text="x"), dict(role="user", text=""), {"nope": 1}, dict(role="user", text="y" * 2000)]
    out = clean_history(h)
    assert len(out) <= MAX_HISTORY_TURNS and all(t["role"] in ("user", "assistant") for t in out) and all(len(t["text"]) <= MAX_TURN_CHARS for t in out)
    assert clean_history(None) == []


# ------------------------------------------------------------------ greetings, thanks, help
@pytest.mark.parametrize("q,kind", [("hi", "greeting"), ("Hello!", "greeting"), ("namaste", "greeting"), ("नमस्ते", "greeting"), ("مرحبا", "greeting"), ("thanks", "thanks"), ("shukriya", "thanks"),
                                    ("شكرا", "thanks"), ("bye", "bye"), ("what can you do?", "help"), ("aap kya kar sakte ho", "help")])
def test_chat_replies(q, kind):
    p = prepare(q, [])
    assert p.kind == kind and p.reply


def test_chat_replies_come_in_the_customers_language():
    assert "Namaste" in prepare("namaste", []).reply and "नमस्ते" in prepare("नमस्ते", []).reply and "مرحباً" in prepare("مرحبا", []).reply


@pytest.mark.parametrize("q", ["hi my card is lost", "hello I lost my debit card", "thanks but I think this is fraud", "What is the processing fee, thanks?"])
def test_a_message_with_real_content_is_not_swallowed_by_small_talk(q):
    assert prepare(q, []).kind is None or prepare(q, []).kind == "thanks" and "fee" not in q


def test_uploaded_document_questions_skip_the_kfs_chat_replies():
    assert prepare("hi", [], allow_chat=False).kind is None and prepare("tell me more", [], allow_chat=False).kind is None


# ------------------------------------------------------------------ the answer-model wrapper keeps the script
class Inner:
    name = "inner"

    def __init__(self):
        self.calls = []

    def generate(self, system, user):
        self.calls.append((system, user))
        return "ok [1]"


def prompt(q):
    return f"Question: {q}\n\nEvidence:\n[1] (KFS page 2) Maximum loan amount: AED 5 million"


def test_a_hinglish_conversation_gets_a_roman_letters_only_instruction_even_if_the_rewritten_question_looks_english():
    inner = Inner()
    token = FORCE_LANG.set("hinglish")
    try:
        LanguageLLM(inner).generate("SYSTEM", prompt(f"iske bare mai btao  [earlier question: {Q1}]"))
    finally:
        FORCE_LANG.reset(token)
    system = inner.calls[0][0]
    assert "Hinglish" in system and "do NOT use Devanagari" in system and "Roman" in system


def test_english_questions_also_get_the_same_script_rule():
    inner = Inner()
    LanguageLLM(inner).generate("SYSTEM", prompt("What is the maximum loan amount?"))
    assert "SAME SCRIPT" in inner.calls[0][0] and "never in Devanagari" in inner.calls[0][0]


# ------------------------------------------------------------------ the assistant end to end (stub retriever, scripted model)
class Spy:
    """Records what the pipeline searched, and returns one fixed piece of evidence."""

    def __init__(self):
        self.queries = []
        self.units = []

    def search(self, question, k=5, products=()):
        self.queries.append(question)
        return RetrievalResult([Evidence("T2-1", "Maximum loan amount: Salary Transfer Loan: Up to AED 5 million for UAE Nationals and AED 2 million for expatriates", 2)], True)


@pytest.fixture(scope="module")
def facts():
    return build_rows()


def make(tmp_path, facts, reply="The maximum is up to AED 5 million. [1]"):
    spy, llm = Spy(), ScriptedLLM(reply)
    a = Assistant(ProductNameRouter(), spy, LanguageLLM(llm), FactIndex(facts), set(), Settings(router="none", log_path=tmp_path / "log.jsonl"), "none", "", "spy")
    return a, spy, llm


def test_a_follow_up_is_searched_and_answered_with_the_earlier_topic_and_the_hinglish_rule(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    ans = a.ask("iske bare mai btao", None, HIST2).to_dict()
    assert ans["status"] == "ANSWERED"
    assert Q1 in spy.queries[0] and spy.queries[0].startswith("iske bare mai btao")        # the search knows what "iske" means
    system, user = llm.calls[0]
    assert Q1 in user and "do NOT use Devanagari" in system                                # the model knows the topic and must stay in Roman letters
    assert not FORCE_LANG.get()                                                            # the language override is always cleaned up


def test_a_greeting_or_thanks_is_answered_without_searching_or_calling_the_model(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    for q, status in [("hi", "SMALLTALK"), ("shukriya", "SMALLTALK")]:
        d = a.ask(q, None, HIST).to_dict()
        assert d["status"] == status and d["answer"] and d["citations"] == []
    assert spy.queries == [] and llm.calls == []


def test_a_follow_up_with_no_history_asks_which_topic_and_does_not_search(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    d = a.ask("kya hai ye", None, None).to_dict()
    assert d["status"] == "CLARIFY" and "kis topic" in d["answer"] and spy.queries == [] and llm.calls == []


def test_safety_always_comes_before_small_talk_and_before_follow_up_handling(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    d = a.ask("hi my card is lost", None, HIST).to_dict()
    assert d["status"] == "SAFETY" and llm.calls == []
    d2 = a.ask("mera card kho gaya hai", None, HIST2).to_dict()
    assert d2["status"] == "SAFETY" and "Card block" in d2["answer"]


def test_an_earlier_unsafe_topic_does_not_hide_a_later_safe_question(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    d = a.ask("What is the processing fee?", None, [dict(role="user", text="I lost my card"), dict(role="assistant", text="...")]).to_dict()
    assert d["status"] == "ANSWERED" and spy.queries == ["What is the processing fee?"]


def test_without_history_everything_behaves_as_before(tmp_path, facts):
    a, spy, llm = make(tmp_path, facts)
    d = a.ask("What is the maximum loan amount?").to_dict()
    assert d["status"] == "ANSWERED" and spy.queries == ["What is the maximum loan amount?"]


# ------------------------------------------------------------------ API
@pytest.fixture
def client(tmp_path, facts):
    a, _, _ = make(tmp_path, facts)
    with TestClient(create_app(a)) as c:
        yield c


def test_api_chat_accepts_history_and_reports_chat_replies_as_supported(client):
    r = client.post("/api/chat", json={"question": "iske bare mai btao", "history": HIST2}).json()
    assert r["status"] == "ANSWERED" and r["supported"] is True
    s = client.post("/api/chat", json={"question": "hi"}).json()
    assert s["status"] == "SMALLTALK" and s["supported"] is True and s["citations"] == []
    c = client.post("/api/chat", json={"question": "kya hai ye"}).json()
    assert c["status"] == "CLARIFY" and c["supported"] is False


def test_api_ask_accepts_history_too(client):
    d = client.post("/ask", json={"question": "tell me more", "history": HIST}).json()
    assert d["status"] == "ANSWERED"


@pytest.mark.parametrize("history", [[dict(role="system", text="x")], [dict(role="user", text="y" * 601)], [dict(role="user", text="q")] * 13])
def test_api_rejects_bad_history_with_a_clear_422(client, history):
    assert client.post("/api/chat", json={"question": "What is the fee?", "history": history}).status_code == 422
