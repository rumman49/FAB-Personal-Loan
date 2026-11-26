"""Router candidates and the e5 retriever adapter. Router tests are mechanics only: the dataset has 26 distinct core questions, so a high
score proves nothing about new wording (see fab/router_eval.py)."""
import pytest

from fab import config
from fab.router import RuleRouter, TfidfRouter, kind_by_intent, mask
from fab.split import QUESTIONS

needs_data = pytest.mark.skipif(not QUESTIONS.exists(), reason="question dataset not found")


@needs_data
def test_every_intent_has_exactly_one_answer_kind():
    k = kind_by_intent()
    assert len(k) == 23 and set(k.values()) == {"POLICY", "PROCESS", "PRODUCT_TERMS", "ILLUSTRATE", "HANDOFF"}


def test_dataset_product_phrases_are_masked_but_not_mapped():
    assert mask("What is the minimum salary for a Personal Loan WITHOUT Salary Transfer?") == "what is the minimum salary for a <product>?"


@needs_data
@pytest.mark.parametrize("q,intent", [
    ("What is the early settlement fee? Can I settle my loan early?", "settle_early"),
    ("Can I reschedule my personal loan with salary transfer if money is tight?", "reschedule"),
    ("What is the minimum salary for a personal loan without salary transfer?", "min_salary"),
    ("Can I cancel my application for a personal loan?", "cancel_application"),
    ("Is VAT added to fees?", "vat_on_fees"),
])
def test_rules_route_clean_questions(q, intent):
    assert RuleRouter().predict_intent(q) == intent


@needs_data
def test_product_phrase_does_not_trigger_the_no_salary_transfer_rule():
    assert RuleRouter().predict_intent("How much is the late payment fee on my personal loan without salary transfer?") == "late_fee"


@needs_data
def test_rules_say_unknown_instead_of_guessing():
    r = RuleRouter().route("What colour is the bank logo?")
    assert r.intent is None and r.answer_kind is None


@needs_data
def test_router_returns_kfs_products_only_when_named():
    r = RuleRouter().route("What is the maximum amount on the Fixed Deposit Loan, how much can I borrow?")
    assert r.products == ["P5"] and r.answer_kind == "ILLUSTRATE"
    assert RuleRouter().route("How much can I borrow through a personal loan with salary transfer?").products == []


@needs_data
def test_tfidf_router_learns_from_train_only_and_handles_a_typo():
    qs = ["what is the late payment fee", "how much is the late payment fee on my loan", "can i reschedule my loan", "can i reschedule if money is tight"]
    r = TfidfRouter().fit(qs, ["late_fee", "late_fee", "reschedule", "reschedule"])
    assert r.predict_intent("whats the late paymnt fee") == "late_fee"


# ---------------------------------------------------------------- e5 retriever (needs the downloaded model and the extraction)
def _model_cached():
    import json
    try:
        return (config.DATA_DIR / "results" / "models.json").exists() and (config.DATA_DIR / "extraction" / "tables.json").exists() and \
            json.loads((config.DATA_DIR / "results" / "models.json").read_text(encoding="utf-8"))["e5"]["local_path"] and True
    except Exception:
        return False


@pytest.fixture(scope="module")
def e5():
    from fab.retrieval_e5 import E5Retriever
    return E5Retriever()


@pytest.mark.skipif(not _model_cached(), reason="e5 model not downloaded (python -m fab.models)")
def test_e5_returns_whole_rows_with_pages_and_scores(e5):
    res = e5.search("What is the early settlement fee?", k=3)
    assert res.covered and len(res.evidence) == 3
    top = res.evidence[0]
    assert top.page == 5 and "Early settlement fee" in top.text and "10,500" in top.text
    assert [e.score for e in res.evidence] == sorted((e.score for e in res.evidence), reverse=True)
    assert len({e.chunk_id for e in res.evidence}) == 3          # parents are not repeated


@pytest.mark.skipif(not _model_cached(), reason="e5 model not downloaded (python -m fab.models)")
def test_e5_keeps_all_five_product_columns_in_a_table_row(e5):
    res = e5.search("What is the maximum loan amount for the Fixed Deposit Loan?", k=1)
    ev = res.evidence[0]
    assert ev.page == 2 and "Salary Transfer Loan (employer not on approved list):" in ev.text and "Fixed Deposit Loan:" in ev.text   # whole row, columns labelled by NAME
    assert not any(f"P{n}:" in ev.text for n in range(1, 6))                                                                             # internal ids never reach the model
    assert ev.products == ("P5",)                                           # best-matching cell is the fixed deposit column


@pytest.mark.skipif(not _model_cached(), reason="e5 model not downloaded (python -m fab.models)")
def test_min_similarity_switches_off_covered(e5):
    from fab.retrieval_e5 import E5Retriever
    strict = E5Retriever(min_similarity=0.99, model=e5.model)
    assert not strict.search("What is the early settlement fee?").covered
