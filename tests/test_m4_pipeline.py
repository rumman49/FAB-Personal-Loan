"""The pipeline with scripted fake models: what the customer sees, and what is only logged."""
import json

import pytest

from fab import config
from fab.facts import build_rows
from fab.guardrails import FactIndex
from fab.llm import LLMError
from fab.pipeline import BLOCKED_TEXT, NOT_COVERED_TEXT, ProductNameRouter, answer_question
from fab.retrieval import Evidence, StaticRetriever

pytestmark = pytest.mark.skipif(not config.PDF_PATH.exists(), reason="PDF not found; set FAB_PDF")

FEE_EV = [Evidence("T5-1", "Processing fee: 1.05% of the principal loan amount. Subject to a minimum of AED 525 and maximum of AED 2,625", 5)]


class FakeLLM:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, 0

    def generate(self, system, user):
        self.calls += 1
        if self.error:
            raise LLMError(self.error)
        return self.reply


@pytest.fixture(scope="module")
def index():
    return FactIndex(build_rows())


def run(q, llm, index, tmp_path, retriever=None):
    retriever = retriever or StaticRetriever({"processing fee": FEE_EV})
    return answer_question(q, router=ProductNameRouter(), retriever=retriever, llm=llm, index=index, log_path=tmp_path / "log.jsonl")


def test_good_answer_gets_a_code_written_source_line(index, tmp_path):
    llm = FakeLLM("The processing fee is 1.05% of the principal loan amount, minimum AED 525, maximum AED 2,625. [1]")
    a = run("What is the processing fee?", llm, index, tmp_path)
    assert a.status == "ANSWERED"
    assert a.text.endswith("page 5") and "Version 18" in a.text
    assert a.sources and str(a.sources[0]).endswith("page 5")
    assert a.facts_status == "UNVERIFIED_DRAFT"


def test_safety_question_never_reaches_the_model_or_retrieval(index, tmp_path):
    llm = FakeLLM("should not be used")
    a = run("I lost my card", llm, index, tmp_path)
    assert a.status == "SAFETY" and llm.calls == 0 and a.reason == "lost_or_stolen_card" and "sponsor_text_missing" in a.flags


def test_refusal_and_out_of_scope(index, tmp_path):
    llm = FakeLLM("x")
    assert run("Will I be approved for a loan?", llm, index, tmp_path).status == "REFUSED"
    assert run("What is the car loan rate?", llm, index, tmp_path).status == "OUT_OF_SCOPE"
    assert llm.calls == 0


def test_not_covered_question_is_handed_over(index, tmp_path):
    llm = FakeLLM("x")
    a = run("Does the bank allow part payment?", llm, index, tmp_path)
    assert a.status == "NOT_COVERED" and a.text == NOT_COVERED_TEXT and llm.calls == 0


def test_bad_number_is_blocked_and_the_draft_is_only_logged(index, tmp_path):
    draft = "The processing fee is AED 3,000. [1]"
    a = run("What is the processing fee?", FakeLLM(draft), index, tmp_path)
    assert a.status == "GUARDRAIL_BLOCKED" and a.text == BLOCKED_TEXT and "3,000" not in a.text
    rec = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["draft"] == draft and rec["violations"][0]["code"] == "unsupported_number"


def test_missing_citation_is_blocked(index, tmp_path):
    a = run("What is the processing fee?", FakeLLM("The processing fee is 1.05% of the principal loan amount."), index, tmp_path)
    assert a.status == "CITATION_BLOCKED" and a.text == BLOCKED_TEXT


def test_model_down_gives_a_safe_answer(index, tmp_path):
    a = run("What is the processing fee?", FakeLLM(error="connection refused"), index, tmp_path)
    assert a.status == "LLM_UNAVAILABLE" and a.text == BLOCKED_TEXT


def test_every_question_is_logged(index, tmp_path):
    for q in ("I lost my card", "What is the processing fee?", "Does the bank allow part payment?"):
        run(q, FakeLLM("The processing fee is 1.05% of the principal loan amount. [1]"), index, tmp_path)
    lines = (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and all(json.loads(x)["question"] for x in lines)
