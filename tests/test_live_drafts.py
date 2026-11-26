"""Regression tests built from REAL drafts that the live Groq model (openai/gpt-oss-120b) produced on 2026-11-25.
The first live run blocked most of them because the pipeline did not understand the model's style. Here the drafts are replayed through the
real e5 retriever, router and guardrails with a SCRIPTED model, so these tests are deterministic and need no key. They are not live tests."""
import pytest

from fab import citations, config
from fab.pipeline import NOT_COVERED_TEXT
from tests.test_app import ScriptedLLM, e5, facts, make, router  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists()), reason="needs the PDF and the e5 model")

# Drafts exactly as the live model wrote them (full-width citation brackets, markdown bold, narrow no-break spaces, non-breaking hyphens).
LIVE = {
    "fee": ("What is the early settlement fee?",
            "The early settlement fee is **1.05 % of the principal balance amount, subject to a maximum of AED 10,500**【1】."),
    "salary": ("What is the minimum salary for the Salary Transfer Loan?",
               "For the Salary Transfer Loan (product P1), the minimum salary requirement is **AED 7,000**【1】."),
    "fd_max": ("What is the maximum loan amount for the Fixed Deposit Loan?",
               "The Fixed Deposit Loan (product P5) allows a maximum loan amount of **up to AED 5 million or 95 % of the fixed‑deposit amount (whichever is lower)** for UAE Nationals and expatriates【1】."),
    "complaint": ("How long does the bank have to answer my complaint?",
                  "The bank must resolve your complaint within 30 business days; if it cannot do so, you may refer the matter to the Ombudsman (Sanadak). This rule applies to all FAB personal‑loan customers, regardless of product or customer group. [1]"),
    "part_payment": ("Can I make a part payment on my loan?", "This is not stated in the Key Facts Statement. Please contact the bank for clarification."),
    "vat": ("Is VAT added to fees?", "This is not stated in the Key Facts Statement. You may wish to ask the bank for clarification."),
}


def test_normaliser_understands_the_live_models_style():
    n = citations.normalise_draft
    assert n("fee **1.05 %** here【1】.") == "fee 1.05 % here [1]."        # a marker is always separated from the text before it (a reader once saw "AED 210[4]" as 2104)
    assert n("AED 210【4】.") == "AED 210 [4]." and n("rate【1】【3】.") == "rate [1][3]."
    assert n("AED 5 million and fixed‑deposit") == "AED 5 million and fixed-deposit"
    assert n("see ［2］") == "see [2]"


@pytest.mark.parametrize("key,page", [("fee", 5), ("salary", 3), ("fd_max", 2), ("complaint", 6)])
def test_live_style_cited_answers_now_pass_with_the_right_page(e5, router, facts, key, page):
    q, draft = LIVE[key]
    d = make(e5, router, facts, ScriptedLLM(draft)).ask(q).to_dict()
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"], d["warnings"])
    assert d["citations"][0]["page"] == page and d["answer"].rstrip().endswith(f"page {page}")
    assert "【" not in d["answer"] and "**" not in d["answer"]          # shown to the customer in plain form


@pytest.mark.parametrize("key", ["part_payment", "vat"])
def test_a_plain_not_stated_reply_is_its_own_status_with_no_source_line(e5, router, facts, key):
    q, draft = LIVE[key]
    d = make(e5, router, facts, ScriptedLLM(draft)).ask(q).to_dict()
    assert d["status"] == "NOT_STATED" and d["refusal_reason"] == "not_stated_in_kfs" and d["citations"] == []
    assert "Source:" not in d["answer"] and d["answer"].startswith("This is not stated in the Key Facts Statement.")


def test_not_stated_does_not_excuse_an_invented_figure(e5, router, facts):
    d = make(e5, router, facts, ScriptedLLM("This is not stated in the Key Facts Statement, but the fee is usually AED 500.")).ask("Is VAT added to fees?").to_dict()
    assert d["status"] == "GUARDRAIL_BLOCKED" and d["refusal_reason"] == "unsupported_number"


def test_not_stated_does_not_excuse_a_claim_with_a_figure_and_no_citation(e5, router, facts):
    d = make(e5, router, facts, ScriptedLLM("This is not stated in the Key Facts Statement. The late fee is 2.10% of the principal balance amount.")).ask("Is VAT added to fees?").to_dict()
    assert d["status"] == "CITATION_BLOCKED"


def test_evidence_shown_to_the_model_has_clean_currency_text(e5):
    ev = e5.search("What is the minimum salary for the Salary Transfer Loan?", 3).evidence
    assert any("AED 7,000" in e.text for e in ev) and not any("AE D" in e.text for e in ev)


def test_internal_product_ids_are_replaced_by_product_names_before_the_customer_sees_them():
    out = citations.normalise_draft("FAB Personal Loan (P1) allows AED 7,000 [1]. Maximum period is 48 months for P2, P5.")
    assert "P1" not in out and "P2" not in out and "P5" not in out
    assert "(Salary Transfer Loan)" in out and "Fixed Deposit Loan" in out
    assert citations.normalise_draft("The P95 report") == "The P95 report"                      # only the five real ids, as whole words


def test_a_live_style_answer_with_ids_is_shown_with_names(e5, router, facts):
    q, _ = LIVE["salary"]
    d = make(e5, router, facts, ScriptedLLM("For FAB Personal Loan (P1), the minimum salary requirement is AED 7,000 [1].")).ask(q).to_dict()
    assert d["status"] == "ANSWERED" and "(P1)" not in d["answer"] and "(Salary Transfer Loan)" in d["answer"]
