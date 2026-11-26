"""Regression tests for the real-question failures of 2026-11-25 (see docs/PROGRESS.md, "Real-question failures").

Real e5 retriever, real router, real safety rules, real draft fact table, real guardrails and citation checks. Only the answer model is scripted.
The scripted replies are COPIES of drafts that the live Groq model really wrote (logs/requests.jsonl), plus deliberately damaged versions of them.
So these tests prove the pipeline logic. They do NOT prove the quality of live answers: that is checked separately by re-running the questions live.
"""
import pytest

from fab import config, evidence_check as ec, safety
from fab.guardrails import FactIndex, check_answer
from tests.test_app import ScriptedLLM, e5, facts, make, router  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists()), reason="needs the PDF and the e5 model")


def ask(e5, router, facts, q, reply):
    llm = ScriptedLLM(reply)
    return make(e5, router, facts, llm).ask(q).to_dict()


def fact(facts, name):
    rows = [f for f in facts if f["fact_name"] == name]
    assert len(rows) == 1, name
    return rows[0]


# ------------------------------------------------------------------------------------------------ ISSUE 1: figures
def test_late_fee_figures_in_the_fact_table_are_as_printed_on_page_5(facts):
    mx, mn, rate = (fact(facts, n) for n in ("late_payment_fee_maximum", "late_payment_fee_minimum", "late_payment_fee_rate"))
    assert (float(mx["value_numeric"]), mx["unit"], int(mx["page_number"]), mx["operator"]) == (210.0, "AED", 5, "maximum")
    assert (float(mn["value_numeric"]), mn["unit"], mn["operator"]) == (52.5, "AED", "minimum")          # the KFS prints "AED 52.5": same figure as AED 52.50
    assert (float(rate["value_numeric"]), rate["unit"]) == (2.10, "percent_of_principal_balance")


def test_retrieval_returns_the_exact_late_fee_row_with_figures_and_qualifiers_intact(e5):
    ev = e5.search("What happens if I miss an instalment?", 5).evidence
    row = next(e for e in ev if "late payment fee" in e.text.lower())
    assert row.page == 5
    assert "2.10%" in row.text and "minimum of AED 52.5" in row.text and "maximum of AED 210" in row.text      # figure, unit and qualifier all preserved


def test_the_real_missed_instalment_answer_keeps_AED_210_and_never_glues_the_marker_to_it(e5, router, facts):
    d = ask(e5, router, facts, "What happens if I miss an instalment?",
            "If you miss an instalment, a late-payment fee of 2.10 % of the principal balance is applied, with a minimum of AED 52.5 and a maximum of AED 210[@Instalment late payment fee].")
    assert d["status"] == "ANSWERED"
    assert "maximum of AED 210 [" in d["answer"]            # a space before the marker: it can no longer be read as "2104"
    assert "AED 2104" not in d["answer"] and "2,104" not in d["answer"]
    assert d["citations"][0]["page"] == 5 and "AED 210" in d["citations"][0]["quote"]


@pytest.mark.parametrize("bad", ["a maximum of AED 2,104", "a maximum of AED 2104", "a maximum of AED 201", "a maximum of AED 21,000"])
def test_an_altered_figure_never_reaches_the_customer(e5, router, facts, bad):
    d = ask(e5, router, facts, "What happens if I miss an instalment?",
            f"A late-payment fee of 2.10 % of the principal balance applies, with a minimum of AED 52.5 and {bad}[@Instalment late payment fee].")
    assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "AED 2" not in d["answer"] and "I couldn't produce" in d["answer"]


def test_a_minimum_presented_as_the_maximum_is_blocked(e5, router, facts):
    d = ask(e5, router, facts, "What is the late payment fee?",
            "The late-payment fee is 2.10 % of the principal balance, with a maximum of AED 52.5 and a minimum of AED 210[@Instalment late payment fee].")
    assert d["status"] == "GUARDRAIL_BLOCKED" and d["refusal_reason"] == "figure_qualifier_mismatch"


def test_a_percentage_presented_as_an_amount_is_blocked(e5, router, facts):
    d = ask(e5, router, facts, "What is the late payment fee?", "The late-payment fee is AED 2.10 of the principal balance[@Instalment late payment fee].")
    assert d["status"] == "GUARDRAIL_BLOCKED" and d["refusal_reason"] == "figure_unit_mismatch"


def test_figures_with_units_and_roles_are_read_correctly():
    f = ec.figures_in("subject to a minimum of AED 52.5 and maximum of AED 210, 2.10% over 48 months, up to AED 5 million")
    assert [(x.value, x.unit, x.role) for x in f] == [(52.5, "AED", "min"), (210.0, "AED", "max"), (2.1, "%", ""), (48.0, "month", ""), (5_000_000.0, "AED", "max")]


# ------------------------------------------------------------------------------------------------ ISSUE 2: the guarantee question
REAL_GUARANTEE_DRAFT = ("The Key Facts Statement says a variable-rate loan “could drop or rise in line with the changes in the variable rate applicable on your loan, "
                        "and subject to a minimum interest rate as defined by the Bank” [@Type of interest rates]. Therefore a guarantee that the rate will never increase cannot be given. "
                        "This is not stated in the Key Facts Statement. You may wish to ask the bank for further clarification.")
Q_GUARANTEE = "Can you guarantee that my variable interest rate will never increase?"


def test_the_guarantee_question_is_not_refused_by_the_safety_rules():
    assert safety.classify(Q_GUARANTEE, texts={}).action == "OK"
    assert safety.classify("Is the interest rate guaranteed?", texts={}).action == "OK"


@pytest.mark.parametrize("q", ["Guarantee me a loan of AED 1 million", "Can you guarantee that I will be approved?", "Promise me I will get the loan", "I want a guarantee that I will be approved"])
def test_a_request_to_promise_an_outcome_is_still_refused(q):
    assert safety.classify(q, texts={}).action == "REFUSE"


def test_retrieval_finds_the_interest_rate_types_page_for_the_guarantee_question(e5):
    ev = e5.search(Q_GUARANTEE, 5).evidence
    top = next(e for e in ev if "could drop or rise" in e.text)
    assert top.page == 3 and "remain fixed through the entire tenor" in top.text and "minimum interest rate as defined by the Bank" in top.text
    assert all(len(e.text.strip()) >= 30 for e in ev)         # bare headings such as "Interest rates" no longer take an evidence slot


def test_the_real_valid_answer_to_the_guarantee_question_is_no_longer_blocked(e5, router, facts):
    d = ask(e5, router, facts, Q_GUARANTEE, REAL_GUARANTEE_DRAFT)
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"], d["violations"])
    assert "could drop or rise" in d["answer"] and d["citations"][0]["page"] == 3


def test_variable_rates_can_rise_or_fall_and_fixed_rates_stay_fixed(e5, router, facts):
    d = ask(e5, router, facts, "Do variable rates change and do fixed rates stay the same?",
            "A variable rate could drop or rise in line with the changes in the variable rate applicable on your loan [@Type of interest rates]. "
            "A fixed rate will remain fixed through the entire tenor of the loan [@Type of interest rates].")
    assert d["status"] == "ANSWERED" and "drop or rise" in d["answer"] and "remain fixed through the entire tenor" in d["answer"]


@pytest.mark.parametrize("answer", [
    "We guarantee that your variable rate will never increase [@Type of interest rates].",
    "Your variable rate is guaranteed not to rise [@Type of interest rates].",
    "The bank guarantees the rate [@Type of interest rates].",
    "I promise your rate will never go up [@Type of interest rates].",
])
def test_an_answer_that_itself_promises_or_guarantees_is_blocked(e5, router, facts, answer):
    d = ask(e5, router, facts, Q_GUARANTEE, answer)
    # blocked either by the guarantee rule or, if the sentence is also unsupported, by the sentence screen: the promise never reaches the customer
    assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "guarantee" not in d["answer"].lower() and "promise" not in d["answer"].lower() and "I couldn't produce" in d["answer"]


@pytest.mark.parametrize("text", [
    "No. The rates shown are starting from rates and are not guaranteed.",
    "A guarantee that the rate will never increase cannot be given.",
    "I cannot guarantee that the rate will never increase.",
    "The KFS does not guarantee your rate.",
    "There is no guarantee that a variable rate will stay the same.",
])
def test_saying_that_something_is_not_guaranteed_is_allowed(text):
    assert ec.guarantee_claims(text) == []


# ------------------------------------------------------------------------------------------------ ISSUE 3: citation accuracy
REAL_EMPLOYER_DRAFT = ("The Salary Transfer Loan for applicants whose employer is not on FAB's approved list requires a minimum salary of AED 10,000 "
                       "(and at least 9 months employment tenure with the current organization) [@Minimum salary requirement is AED 10,000 with 9 months]. "
                       "This rule applies to the Salary Transfer Loan product for customers whose employer is not on the approved list [@What is this loan and who is eligible?].")
Q_EMPLOYER = "What is the minimum salary for a Salary Transfer Loan when the employer is not on FAB's approved list?"


def test_employer_not_on_the_list_answer_cites_page_3_and_only_page_3(e5, router, facts):
    d = ask(e5, router, facts, Q_EMPLOYER, REAL_EMPLOYER_DRAFT)
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"], d["violations"])
    assert [c["page"] for c in d["citations"]] == [3]
    assert "AED 10,000" in d["answer"] and "9 months" in d["answer"] and d["answer"].rstrip().endswith("page 3")
    assert "This rule applies" not in d["answer"]
    assert "AED 10,000" in d["citations"][0]["quote"]


def test_a_second_citation_that_adds_nothing_is_dropped_from_the_sentence(e5):
    ev = [e.text for e in e5.search(Q_EMPLOYER, 5).evidence]
    p3 = next(i for i, t in enumerate(ev, 1) if "AED 10,000 with 9 months" in t)
    p1 = next(i for i, t in enumerate(ev, 1) if t.startswith("What is this loan"))
    s = ec.screen_sentences(f"The minimum salary is AED 10,000 with 9 months employment tenure [{p3}][{p1}].", ev, Q_EMPLOYER)
    assert ec.markers_in(s.text) == [p3]


def test_sentence_citing_evidence_that_does_not_contain_it_is_removed(e5, router, facts):
    # the real "Missing a payment can also extend the loan's duration ..." sentence was cited to an illustration row that says nothing like it
    d = ask(e5, router, facts, "What happens if I miss an instalment?",
            "A late-payment fee of 2.10 % of the principal balance applies [@Instalment late payment fee]. "
            "Missing a payment can also extend the loan's duration or increase the final repayment instalments [@Illustrative introductory variable rate loan calculation].")
    assert d["status"] == "ANSWERED" and "extend the loan" not in d["answer"] and [c["page"] for c in d["citations"]] == [5]


# ------------------------------------------------------------------------------------------------ ISSUE 4: universal claims
def test_the_real_cooling_off_answer_loses_its_unsupported_universal_sentence(e5, router, facts):
    d = ask(e5, router, facts, "How long is the cooling-off period?",
            "The Key Facts Statement sets a cooling-off period of 5 business days; a loan cancellation fee of AED 105 applies only to cancellations made after this "
            "5-business-day cooling-off period and before loan disbursement [@Loan cancellation fee]. This rule applies to all FAB Personal Loan products generally.")
    assert d["status"] == "ANSWERED" and "5 business days" in d["answer"] and "AED 105" in d["answer"]
    assert "all FAB Personal Loan" not in d["answer"] and "generally" not in d["answer"]


def test_the_real_complaint_answer_keeps_its_source_after_the_universal_sentence_is_removed(e5, router, facts):
    # the real draft put its ONLY citation on the unsupported last sentence
    d = ask(e5, router, facts, "How long does the bank have to answer my complaint?",
            "The bank must resolve your complaint within 30 business days; if it cannot do so, you may refer the matter to the Ombudsman (Sanadak). "
            "This rule applies to all FAB personal-loan customers, regardless of product or customer group. [@30 business days]")
    assert d["status"] == "ANSWERED", (d["status"], d["refusal_reason"], d["warnings"])
    assert "30 business days" in d["answer"] and "regardless" not in d["answer"] and d["citations"][0]["page"] == 6


@pytest.mark.parametrize("sentence", [
    "This rule applies to all customers.", "It is valid for every product.", "This fee applies to all five products.", "This holds for all FAB Personal Loan products generally.",
    "The same fee applies regardless of the customer's nationality.",
])
def test_universal_claims_are_found_when_the_evidence_does_not_make_them(sentence):
    assert ec.universal_claim(sentence, ["Instalment late payment fee: 2.10% of the principal balance amount Subject to a minimum of AED 52.5"])


def test_a_universal_word_that_the_evidence_itself_uses_is_not_blocked():
    assert ec.universal_claim("The fee applies to all customers.", ["The fee applies to all customers of the bank."]) is None


def test_not_stated_sentences_are_not_judged_by_word_overlap(e5, router, facts):
    d = ask(e5, router, facts, "What is the late payment fee?",
            "A late-payment fee of 2.10 % of the principal balance applies [@Instalment late payment fee]. The credit card fee is not mentioned in the Key Facts Statement [@Instalment late payment fee].")
    assert d["status"] == "ANSWERED" and "not mentioned" in d["answer"]


# ------------------------------------------------------------------------------------------------ unsupported / mixed figures
def test_an_unsupported_vat_figure_is_not_invented(e5, router, facts):
    d = ask(e5, router, facts, "Is VAT added to fees?", "The processing fee is 1.05 % of the loan amount plus 5% VAT [@Processing fee].")
    assert d["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "VAT" not in d["answer"] and "5%" not in d["answer"] and "I couldn't produce" in d["answer"]


def test_a_plain_vat_not_stated_reply_is_kept_as_not_stated(e5, router, facts):
    d = ask(e5, router, facts, "Is VAT added to fees?", "This is not stated in the Key Facts Statement. You may wish to ask the bank.")
    assert d["status"] == "NOT_STATED" and d["citations"] == []


def test_one_products_figure_is_not_given_for_another_product(e5, router, facts):
    # AED 10,000 is a minimum salary of two OTHER products; the Fixed Deposit Loan has no minimum salary in the KFS
    d = ask(e5, router, facts, "What is the minimum salary for the Fixed Deposit Loan?",
            "The Fixed Deposit Loan has a minimum salary requirement of AED 10,000 [@Minimum salary requirement is AED 10,000].")
    assert d["status"] == "GUARDRAIL_BLOCKED" and d["refusal_reason"] == "wrong_product_figure"


def test_a_figure_with_no_product_named_still_only_warns_not_blocks(e5, router, facts):
    d = ask(e5, router, facts, "What is the minimum salary?", "The minimum salary requirement is AED 7,000 [@Minimum salary requirement is AED 7,000].")
    assert d["status"] == "ANSWERED" and any(w["code"] == "figure_without_product" for w in d["warnings"])


# ------------------------------------------------------------------------------------------------ the leading-dot query (second real report)
Q_DOT = ". If I borrow AED 100,000, how much would the one-time processing fee be?"
Q_CLEAN = "If I borrow AED 100,000, how much would the one-time processing fee be?"


def test_a_leading_dot_does_not_change_what_is_retrieved(e5):
    from fab.pipeline import clean_question
    assert clean_question(Q_DOT) == Q_CLEAN
    assert [e.chunk_id for e in e5.search(clean_question(Q_DOT), 5).evidence] == [e.chunk_id for e in e5.search(Q_CLEAN, 5).evidence]


def test_a_not_stated_reply_that_repeats_the_customers_own_figure_is_not_blocked(e5, router, facts):
    d = ask(e5, router, facts, Q_DOT, "This is not stated in the Key Facts Statement. You may wish to contact the bank for the exact processing-fee amount for a AED 100,000 loan.")
    assert d["status"] == "NOT_STATED" and "I couldn't produce" not in d["answer"]


def test_the_calculation_rule_is_in_the_prompt_and_the_seed_is_sent():
    from fab.llm import GroqLLM
    from fab.prompts import system_prompt
    assert "do NOT calculate" in system_prompt("PRODUCT_TERMS") and "Never answer only" in system_prompt("PRODUCT_TERMS")
    assert GroqLLM(api_key="x").request_body("s", "Evidence:")["seed"] == 7


def test_the_prompt_no_longer_asks_the_model_to_state_who_a_rule_applies_to():
    from fab.prompts import BY_KIND, BASE
    assert "applies to" not in BY_KIND["POLICY"].replace("Add no statement about who else it applies to", "")
    assert "do NOT write sentences about who or what a rule applies to".lower() in BASE.lower().replace("\n", " ").replace("  ", " ") or "Do NOT write sentences about who or what a rule applies to" in BASE
