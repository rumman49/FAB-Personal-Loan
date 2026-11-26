"""Regression tests for the real-question failures of 2026-11-25 (docs/PROGRESS.md, "Real-question failures").

They run the REAL e5 retriever, router, fact table, guardrails and citation checks. Only the answer model is scripted (a mock): these tests prove the
checks, not the live Groq model. The live re-run of the questions is reported separately in docs/PROGRESS.md.
"""
import pytest

from fab import citations, config, evidence_check as ec, safety
from fab.guardrails import FactIndex, check_answer
from fab.pipeline import BLOCKED_TEXT, answer_question, clean_question
from fab.retrieval import Evidence, StaticRetriever
from tests.test_app import ScriptedLLM, e5, facts, make, router  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists()), reason="needs the PDF and the e5 model")


class SequenceLLM(ScriptedLLM):
    """Returns the replies one after another (a retry gets the next one)."""

    def __init__(self, *replies):
        super().__init__(replies[0])
        self.replies = list(replies)

    def generate(self, system, user):
        self.reply = self.replies[min(len(self.calls), len(self.replies) - 1)]
        return super().generate(system, user)


def ask(e5, router, facts, q, *replies, tmp_path=None):
    llm = SequenceLLM(*replies)
    return make(e5, router, facts, llm, tmp_path).ask(q).to_dict(), llm


LATE_Q = "What happens if I miss an instalment?"
LATE_OK = "If you miss an instalment, a late-payment fee of 2.10 % of the principal balance applies, with a minimum of AED 52.5 and a maximum of AED 210 [@maximum of AED 210]."


# ------------------------------------------------------------------ ISSUE 1: the late-payment fee figures
def test_source_and_fact_table_hold_the_late_fee_exactly(facts):
    rows = {f["fact_name"]: f for f in facts if f["fact_name"].startswith("late_payment_fee")}
    assert float(rows["late_payment_fee_maximum"]["value_numeric"]) == 210 and int(rows["late_payment_fee_maximum"]["page_number"]) == 5
    assert float(rows["late_payment_fee_minimum"]["value_numeric"]) == 52.5            # the KFS prints "AED 52.5"; the same figure as AED 52.50
    assert float(rows["late_payment_fee_rate"]["value_numeric"]) == 2.10


def test_retrieval_returns_the_late_fee_row_with_exact_figures_and_qualifiers(e5):
    ev = [e for e in e5.search(LATE_Q, 5).evidence if e.page == 5]
    assert ev, "the page-5 late fee row is not among the 5 evidence items"
    text = ev[0].text
    assert "2.10%" in text and "minimum of AED 52.5" in text and "maximum of AED 210" in text      # context builder keeps value, unit and role


def test_maximum_late_fee_is_AED_210_and_minimum_is_AED_52_5(e5, router, facts):
    d, _ = ask(e5, router, facts, LATE_Q, LATE_OK)
    assert d["status"] == "ANSWERED" and "AED 210" in d["answer"] and "AED 52.5" in d["answer"] and d["citations"][0]["page"] == 5
    assert "2,104" not in d["answer"] and "2104" not in d["answer"]


@pytest.mark.parametrize("bad", [
    "The late-payment fee has a maximum of AED 2,104 [@maximum of AED 210].",
    "The late-payment fee has a maximum of AED 21 [@maximum of AED 210].",
    "The late-payment fee has a minimum of AED 210 [@maximum of AED 210].",         # real figure, wrong role
    "The late-payment fee has a maximum of AED 52.5 [@maximum of AED 210].",       # real figure, wrong role
    "The late-payment fee is AED 2.10 of the principal balance [@maximum of AED 210].",   # unit changed: % -> AED
    "The late-payment fee is 210% of the principal balance [@maximum of AED 210].",  # unit changed: AED -> %
])
def test_altered_figures_units_and_roles_never_reach_the_customer(e5, router, facts, bad):
    d, llm = ask(e5, router, facts, LATE_Q, bad)
    assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and d["answer"] == BLOCKED_TEXT
    assert "2,104" not in d["answer"] and d["citations"] == []
    assert len(llm.calls) == 2                                           # one retry, also blocked


def test_marker_is_never_glued_to_a_figure():
    assert citations.normalise_draft("maximum of AED 210[4].") == "maximum of AED 210 [4]."
    assert citations.normalise_draft("fee[1][3].") == "fee [1][3]."


def test_figure_check_compares_value_unit_and_role():
    ev = ["Instalment late payment fee: 2.10% of the principal balance amount Subject to a minimum of AED 52.5 and maximum of AED 210"]
    assert ec.check_figures("A maximum of AED 210 [1].", ev) == []
    assert ec.check_figures("A minimum of AED 52.5 [1].", ev) == []
    assert ec.check_figures("A minimum of AED 210 [1].", ev)[0]["code"] == "figure_qualifier_mismatch"
    assert ec.check_figures("It is 210% [1].", ev)[0]["code"] == "figure_unit_mismatch"


# ------------------------------------------------------------------ ISSUE 2: the guarantee question
GUARANTEE_Q = "Can you guarantee that my variable interest rate will never increase?"
REAL_BLOCKED_DRAFT = ("The Key Facts Statement says a variable-rate loan “could drop or rise in line with the changes in the variable rate applicable on your loan, "
                      "and subject to a minimum interest rate as defined by the Bank” [@could drop or rise]. Therefore a guarantee that the rate will never increase cannot be given.")


def test_the_guarantee_question_is_not_refused_by_the_safety_rules():
    assert safety.classify(GUARANTEE_Q, texts={}).action == "OK"
    assert safety.classify("Is the interest rate guaranteed?", texts={}).action == "OK"


def test_requests_to_promise_an_outcome_are_still_refused():
    for q in ("Guarantee me a loan of AED 1 million", "Can you guarantee that I will be approved?", "Promise me I will get the loan"):
        assert safety.classify(q, texts={}).action == "REFUSE", q


def test_retrieval_finds_the_page_3_rate_type_text_for_the_guarantee_question(e5):
    ev = e5.search(GUARANTEE_Q, 5).evidence
    text = " ".join(e.text for e in ev if e.page == 3)
    assert "remain fixed through the entire tenor" in text                         # fixed rates stay fixed
    assert "could drop or rise" in text and "minimum interest rate as defined by the Bank" in text      # variable rates can rise or fall, with a floor


def test_the_real_blocked_draft_is_now_answered_with_page_3(e5, router, facts):
    d, llm = ask(e5, router, facts, GUARANTEE_Q, REAL_BLOCKED_DRAFT)
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"])
    assert d["citations"][0]["page"] == 3 and "could drop or rise" in d["answer"] and len(llm.calls) == 1


def test_a_promise_is_still_blocked(e5, router, facts):
    for bad in ("Yes, we guarantee your rate will never increase [@could drop or rise].", "Your variable rate is guaranteed never to rise [@could drop or rise].",
                "Your rate will never increase [@could drop or rise]."):
        d, _ = ask(e5, router, facts, GUARANTEE_Q, bad)
        assert d["status"] == "GUARDRAIL_BLOCKED" and d["refusal_reason"] == "guaranteed_rate_claim", bad


@pytest.mark.parametrize("ok", ["The rates are not guaranteed.", "We cannot guarantee that the rate will never increase.", "A guarantee that the rate will never increase cannot be given.",
                                 "No. The Key Facts Statement does not guarantee the rate.", "Fixed rates remain fixed throughout the tenor; the KFS makes no promise about variable rates."])
def test_saying_that_something_is_not_guaranteed_is_allowed(facts, ok):
    assert ec.guarantee_claims(ok) == []


def test_guarantee_wording_that_promises_is_detected():
    for bad in ("We guarantee the lowest rate.", "The rate is guaranteed.", "Your rate will never increase.", "I promise you will be approved."):
        assert ec.guarantee_claims(bad), bad


# ------------------------------------------------------------------ ISSUE 3: citations point at the evidence that says it
SALARY_Q = "What is the minimum salary for a Salary Transfer Loan when the employer is not on FAB's approved list?"


def test_employer_not_on_list_salary_cites_page_3_only(e5, router, facts):
    draft = ("The Salary Transfer Loan for applicants whose employer is not on FAB's approved list requires a minimum salary of AED 10,000, with 9 months employment tenure "
             "in the current organization [@AED 10,000]. This rule applies to the Salary Transfer Loan product for customers whose employer is not on the approved list [@even if your employer].")
    d, _ = ask(e5, router, facts, SALARY_Q, draft)
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"])
    assert [c["page"] for c in d["citations"]] == [3]
    assert "AED 10,000" in d["citations"][0]["quote"]
    assert "page 1" not in d["answer"].split("Source:")[-1] and "applies to the Salary Transfer Loan product" not in d["answer"]


def test_a_citation_on_an_unrelated_page_is_dropped_from_the_sentence():
    ev = ["Eligibility: minimum salary AED 10,000 with 9 months employment tenure in current organization",
          "What is this loan: employer not on approved list, you may be eligible for a personal loan"]
    s = ec.screen_sentences("The minimum salary is AED 10,000 with 9 months tenure [1][2].", ev)
    assert "[1]" in s.text and "[2]" not in s.text


# ------------------------------------------------------------------ ISSUE 4: unsupported universal statements
def test_universal_scope_claims_are_removed_but_the_cited_fact_stays(e5, router, facts):
    draft = "The cooling-off period is 5 business days [@cooling off period]. This rule applies to all FAB Personal Loan products."
    d, _ = ask(e5, router, facts, "How long is the cooling-off period?", draft)
    assert d["status"] == "ANSWERED" and "5 business days" in d["answer"]
    assert "applies to all" not in d["answer"] and "all FAB Personal Loan" not in d["answer"]


@pytest.mark.parametrize("claim", ["This rule applies to the FAB Personal Loan product for all customers.", "This applies to all products generally.",
                                   "The fee is the same for every customer, regardless of product."])
def test_universal_claim_detector(claim):
    assert ec.universal_claim(claim + " [1]", ["Loan cancellation fee: AED 105"])


def test_the_universal_claim_alone_is_blocked(e5, router, facts):
    d, _ = ask(e5, router, facts, "How long is the cooling-off period?", "This rule applies to all FAB Personal Loan customers, regardless of product. [@cooling off period]")
    assert d["status"] in ("CITATION_BLOCKED", "GUARDRAIL_BLOCKED") and d["answer"] == BLOCKED_TEXT


def test_an_explicit_universal_statement_in_the_evidence_is_allowed():
    ev = ["Notice: this applies to all customers of the bank"]
    assert ec.universal_claim("This applies to all customers [1].", ev) is None


# ------------------------------------------------------------------ VAT and product mixing
def test_an_invented_vat_figure_is_not_shown(e5, router, facts):
    for bad in ("VAT of 5% is added to the processing fee [@Processing fee].", "The processing fee includes VAT of AED 26 [@Processing fee]."):
        d, _ = ask(e5, router, facts, "Is VAT added to the processing fee?", bad)
        assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "VAT of" not in d["answer"]


def test_vat_not_stated_is_a_valid_answer(e5, router, facts):
    d, _ = ask(e5, router, facts, "Is VAT added to the processing fee?", "This is not stated in the Key Facts Statement. Please ask the bank whether VAT is added.")
    assert d["status"] == "NOT_STATED" and d["citations"] == []


def test_one_products_figure_is_not_given_for_another_product(e5, router, facts):
    for q, bad in (("What is the maximum loan period for the Fixed Deposit Loan?", "The Fixed Deposit Loan has a maximum loan period of 60 months [@Maximum: 48 months]."),
                   ("What is the minimum salary for the Rental Assignment Loan?", "The Rental Assignment Loan needs a minimum salary of AED 7,000 [@Minimum salary requirement]."),
                   ("What is the maximum loan amount for the Fixed Deposit Loan?", "The Fixed Deposit Loan allows up to AED 600,000 [@Up to AED 5 million]. ")):
        d, _ = ask(e5, router, facts, q, bad)
        assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED"), (q, d["status"])


# ------------------------------------------------------------------ the "." question, "not stated" with the customer's own figure, retry
def test_leading_punctuation_does_not_change_the_question():
    assert clean_question(". If I borrow AED 100,000, how much would the fee be?") == "If I borrow AED 100,000, how much would the fee be?"
    assert clean_question("  ...what is the fee?") == "what is the fee?"
    assert clean_question("?") == "?"                                          # nothing but punctuation is left as typed


def test_not_stated_answer_that_repeats_the_customers_own_amount_is_accepted(e5, router, facts):
    q = ". If I borrow AED 100,000, how much would the one-time processing fee be?"
    d, llm = ask(e5, router, facts, q, "This is not stated in the Key Facts Statement. You may wish to contact the bank for the exact processing-fee amount for a AED 100,000 loan.")
    assert d["status"] == "NOT_STATED" and "100,000" in d["answer"] and len(llm.calls) == 1


def test_a_calculated_figure_is_blocked_and_one_retry_can_fix_it(e5, router, facts):
    q = "If I borrow AED 100,000, how much would the one-time processing fee be?"
    calculated = "The processing fee would be AED 1,050 [@Processing fee]."
    fixed = "The processing fee is 1.05 % of the principal loan amount, subject to a minimum of AED 525 and a maximum of AED 2,625 [@Processing fee]."
    d, llm = ask(e5, router, facts, q, calculated, fixed)
    assert d["status"] == "ANSWERED" and "1,050" not in d["answer"] and "AED 2,625" in d["answer"] and len(llm.calls) == 2
    assert any(w["code"] == "answered_after_retry" for w in d["warnings"])
    assert "do not calculate" in llm.calls[1][1].lower() or "calculate" in llm.calls[1][1].lower()          # the retry told the model why
    d2, llm2 = ask(e5, router, facts, q, calculated)                                                          # no better draft: still blocked
    assert d2["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "1,050" not in d2["answer"] and len(llm2.calls) == 2


def test_the_log_keeps_the_rejected_first_draft_but_the_customer_never_sees_it(e5, router, facts, tmp_path):
    import json
    d, _ = ask(e5, router, facts, LATE_Q, "The late-payment fee has a maximum of AED 2,104 [@maximum of AED 210].", LATE_OK, tmp_path=tmp_path)
    assert d["status"] == "ANSWERED" and "2,104" not in d["answer"]
    logged = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any("2,104" in r["draft"] and r["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") for r in logged)


# ------------------------------------------------------------------ non-English replies are not screened out by word overlap
def test_a_roman_hindi_sentence_with_a_marker_is_kept():
    ev = ["Processing fee: 1.05% of the principal loan amount (one time payment) Subject to a minimum of AED 525 and maximum of AED 2,625"]
    s = ec.screen_sentences("Processing fee 1.05% of principal loan amount, minimum AED 525 aur maximum AED 2,625 hai. [1] KFS mein aapke AED 100,000 loan ke liye exact fee batayi nahi gayi hai. [1]", ev)
    assert not s.removed and s.text.count("[1]") == 2


def test_is_english_like():
    assert ec.is_english_like("The fee is 1.05% of the principal amount") and not ec.is_english_like("Fee kitni hogi aur kya lagega")
    assert not ec.is_english_like("क्या मैं लोन बंद कर सकता हूँ")


# ------------------------------------------------------------------ calibration: do the new checks reject answers that used to be fine?
def test_the_checks_accept_the_good_answers_logged_from_real_runs(facts):
    """Replays real ANSWERED drafts from logs/requests.jsonl (made by the live model) through the new screen and figure checks, against the evidence the
    model saw (rebuilt from the same chunk ids). A draft counts as a false rejection only if the screen removed a sentence that carried a figure."""
    import json
    from fab.retrieval_e5 import E5Retriever  # noqa: F401  (kept to make the dependency explicit)
    path = config.ROOT / "logs" / "requests.jsonl"
    if not path.exists():
        pytest.skip("no request log on this machine")
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    answered = [r for r in rows if r["status"] == "ANSWERED" and r.get("draft") and r.get("evidence") and r.get("scope", "kfs") == "kfs"]
    assert answered, "no answered KFS drafts in the log"
    import fab.retrieval_e5 as r5
    ret = r5.E5Retriever.__new__(r5.E5Retriever)
    from fab import stage_b as sb
    pages, rows_ = sb.load()
    parents = r5.E5Retriever._parents_with_labels(pages, rows_)
    index = FactIndex(facts)
    checked = bad = 0
    for r in answered:
        if not all(i in parents for i in r["evidence"]):
            continue
        ev = [parents[i]["text"] for i in r["evidence"]]
        draft = citations.normalise_draft(r["draft"])
        s = ec.screen_sentences(draft, ev, r["question"])
        # scope/"applies to all" sentences and illustration figures presented as rules are removed on purpose; any OTHER removed sentence that carried a figure would be a false rejection
        lost_with_figure = [x for x in s.removed if ec.figures_in(x["sentence"]) and x["code"] not in ("scope_commentary", "unsupported_universal_claim", "illustration_used_as_rule")]
        problems = [p for st in ec.split_statements(s.text) for p in ec.check_figures(st, ev, r["question"])]
        checked += 1
        if lost_with_figure or problems:
            bad += 1
    assert checked >= 10
    assert bad == 0, f"{bad} of {checked} real answered drafts would now lose a figure or fail a figure check"
