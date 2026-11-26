"""Multilingual retrieval: the test set's ground truth, query understanding, product detection and the hybrid retriever's measured floors.
The floors are set at what was MEASURED on 2026-11-25 (data/results/multilingual_hybrid_*.md), not at hopes: a drop below them is a regression.
The questions were written by the AI assistant, so these tests guard the retrieval, they do not prove customer performance."""
import json

import pytest

from fab import config
from fab.eval_multilingual import LANGS, evaluate, is_correct, load_needs, squash
from fab.products import detect_products
from fab.query import normalise, understand

needs_models = pytest.mark.skipif(not ((config.DATA_DIR / "results" / "models.json").exists() and (config.DATA_DIR / "extraction" / "tables.json").exists()),
                                  reason="needs the e5 model and the extraction")


# ------------------------------------------------------------------ the test set itself
def test_every_need_is_asked_in_all_three_languages_with_real_ground_truth():
    for need in load_needs("both"):
        assert all(need.get(l) for l in LANGS), need["id"]
        assert need["page"] in range(1, 7) and need["label"] and need["figures"]
    ids = [n["id"] for n in load_needs("both")]
    assert len(ids) == len(set(ids)) == 16


@needs_models
def test_ground_truth_exists_in_the_real_kfs_for_every_need():
    """Each need must be answerable from the extracted KFS: some row on the stated page carries the label and every figure."""
    from fab.retrieval_e5 import E5Retriever
    from fab.retrieval import Evidence
    r = E5Retriever.__new__(E5Retriever)
    from fab import stage_b as sb
    pages, rows = sb.load()
    parents = E5Retriever._parents_with_labels(pages, rows)
    page_of = {u["parent"]: u["page"] for u in sb.chunk_cell(pages, rows)}
    for need in load_needs("both"):
        ok = [pid for pid, p in parents.items() if is_correct(need, Evidence(pid, p["text"], page_of.get(pid, 0)))]
        assert ok, f"no KFS row satisfies the ground truth of {need['id']} ({need['label']}, {need['figures']})"


def test_a_wrong_row_is_not_counted_correct():
    from fab.retrieval import Evidence
    need = next(n for n in load_needs() if n["id"] == "N1")
    assert is_correct(need, Evidence("x", "Processing fee: 1.05% of the principal loan amount ... minimum of AED 525 and maximum of AED 2,625", 5))
    assert not is_correct(need, Evidence("x", "Processing fee: 1.05% ... AED 525 ... AED 2,625", 4))                         # wrong page
    assert not is_correct(need, Evidence("x", "Instalment late payment fee: 2.10% ... AED 525 ... 1.05% ... 2,625", 5))     # wrong row
    assert not is_correct(need, Evidence("x", "Processing fee: 1.05% ... AED 525", 5))                                       # figure missing


# ------------------------------------------------------------------ query understanding
@pytest.mark.parametrize("q,concept", [
    ("Personal loan ki processing fee kitni hai?", "processing fee"), ("رسوم المعالجة للقرض الشخصي", "processing fee"),
    ("Late payment fee kitni lagti hai?", "instalment late payment fee"), ("كم رسوم التأخر في سداد القسط؟", "instalment late payment fee"),
    ("Loan jaldi band karne par kitni fee lagti hai?", "early settlement fee"), ("What is the fee for settling my loan early?", "early settlement fee"),
    ("ما هي رسوم السداد المبكر", "early settlement fee"), ("समय से पहले लोन बंद करने की फीस क्या है?", "early settlement fee"),
    ("Salary Transfer Loan ke liye minimum salary kitni chahiye?", "minimum salary eligibility"), ("الحد الأدنى للراتب", "minimum salary eligibility"),
    ("Complaint solve karne ke liye bank ke paas kitne din hain, Sanadak?", "complaints resolution Sanadak ombudsman"), ("كم يوماً لدى البنك لحل شكواي", "complaints resolution Sanadak ombudsman"),
    ("What is the largest loan an expatriate can get?", "maximum loan amount")])
def test_concepts_are_recognised_in_every_language(q, concept):
    assert concept in understand(q).concepts


def test_distractors_in_a_long_question_do_not_become_concepts():
    u = understand("Agar main AED 100,000 ka personal loan leta hoon, toh processing fee kitni hogi? Minimum aur maximum charge bhi batao")
    assert u.concepts == ["processing fee"] and u.english == "processing fee"          # the amount and "minimum/maximum charge" are not extra topics


def test_figures_currencies_and_product_names_are_never_changed_by_understanding():
    q = "Fixed Deposit Loan par AED 100,000 ka loan, interest 4.74%"
    u = understand(q)
    assert "100,000" in u.normalised and "4.74%" in u.normalised and "aed" in u.normalised and u.products == ["P5"]
    assert normalise("१०,५०० درهم ٥٠٠") == "10,500 درهم 500"                              # digits become ASCII, nothing else is translated


def test_arabic_spelling_variants_match_one_pattern():
    for q in ["الحد الأقصى لمبلغ القرض", "الحد الاقصى لمبلغ القرض", "الحَدّ الأقصى لمبلغ القرض"]:
        assert understand(q).concept_ids == ["max_amount"]


@pytest.mark.parametrize("q,products", [
    ("Fixed Deposit Loan ka maximum", ["P5"]), ("قرض الوديعة الثابتة", ["P5"]), ("फिक्स्ड डिपॉजिट लोन", ["P5"]), ("قرض التنازل عن الإيجار", ["P4"]),
    ("Rental Assignment Loan", ["P4"]), ("قرض الوافدين الجدد", ["P3"]), ("New to Country loan", ["P3"]), ("قرض تحويل الراتب", ["P1"]),
    ("Salary Transfer Loan", ["P1"]), ("personal loan with salary transfer", []), ("personal loan without salary transfer", []), ("What is the late fee?", [])])
def test_product_names_are_detected_in_every_language_and_the_dataset_labels_stay_unmapped(q, products):
    assert detect_products(q) == products


# ------------------------------------------------------------------ the hybrid retriever (real e5 model)
@pytest.fixture(scope="module")
def hybrid():
    from fab.retrieval_hybrid import build_hybrid
    return build_hybrid()


@pytest.fixture(scope="module")
def e5(hybrid):
    return hybrid.e5


@needs_models
def test_the_failing_hinglish_processing_fee_question_now_finds_the_fee_row_first(hybrid):
    q = "Agar main AED 100,000 ka personal loan leta hoon, toh processing fee kitni hogi? Minimum aur maximum charge bhi batao"
    top = hybrid.search(q, 5).evidence
    assert top[0].page == 5 and top[0].text.startswith("Processing fee:") and "2,625" in top[0].text


@needs_models
def test_results_keep_row_headings_all_five_columns_and_pages(hybrid):
    for e in hybrid.search("What is the maximum loan amount for the Fixed Deposit Loan?", 3).evidence:
        assert 1 <= e.page <= 6 and e.text.split(":")[0]
    row = hybrid.search("What is the maximum loan amount for the Fixed Deposit Loan?", 1).evidence[0]
    assert row.text.startswith("Maximum loan amount:") and all(name in row.text for name in ("Salary Transfer Loan", "New to Country", "Rental Assignment Loan", "Fixed Deposit Loan"))


@needs_models
@pytest.mark.parametrize("lang,q", [("en", "What is the maximum loan amount for the Fixed Deposit Loan?"), ("hinglish", "Fixed Deposit Loan ka maximum loan amount kitna hai?"), ("ar", "ما هو الحد الأقصى لمبلغ قرض الوديعة الثابتة؟")])
def test_product_association_follows_the_question_in_every_language(hybrid, lang, q):
    e = hybrid.search(q, 3).evidence
    row = next(x for x in e if x.text.startswith("Maximum loan amount:"))
    assert row.products == ("P5",)


@needs_models
def test_main_set_floors_hold_in_all_languages(hybrid):
    res = evaluate(hybrid, "test", "main")
    s = res["summary"]
    assert res["consistent_all_three_at_3"] == 10                                          # every need is in the top 3 in all three languages
    assert s["en"]["source@1"] >= 9 and s["hinglish"]["source@1"] >= 8 and s["ar"]["source@1"] >= 8
    assert all(s[l]["source@3"] == 10 and s[l]["figures_at_3"] == 10 for l in LANGS)
    assert all(s[l]["product_ok"] == s[l]["product_n"] == 5 for l in LANGS)                 # product association, including Arabic (was 2/5)


@needs_models
def test_holdout_set_floors_hold(hybrid):
    res = evaluate(hybrid, "test", "holdout")
    s = res["summary"]
    assert res["consistent_all_three_at_3"] == 6
    assert all(s[l]["source@3"] == 6 and s[l]["figures_at_3"] == 6 and s[l]["product_ok"] == s[l]["product_n"] for l in LANGS)


@needs_models
def test_hybrid_is_not_worse_than_the_plain_e5_baseline_on_recall(hybrid, e5):
    base, new = evaluate(e5, "base", "both"), evaluate(hybrid, "new", "both")
    for lang in LANGS:
        assert new["summary"][lang]["source@3"] >= base["summary"][lang]["source@3"]
        assert new["summary"][lang]["product_ok"] >= base["summary"][lang]["product_ok"]
    assert new["consistent_all_three_at_3"] >= base["consistent_all_three_at_3"]


@needs_models
def test_english_questions_with_no_known_concept_still_work_like_before(hybrid):
    ev = hybrid.search("Is there anything about notice before the bank changes the terms?", 5).evidence
    assert ev and all(e.page in range(1, 7) for e in ev)


@needs_models
def test_the_saved_result_files_match_what_the_retriever_does_today(hybrid):
    saved = json.loads((config.DATA_DIR / "results" / "multilingual_hybrid_main.json").read_text(encoding="utf-8"))
    now = evaluate(hybrid, "hybrid", "main")
    assert saved["summary"] == now["summary"]                                              # the reported numbers are reproducible, not hand-typed


# ------------------------------------------------------------------ the "starting from" guardrail in other languages
@pytest.fixture(scope="module")
def fact_index():
    from fab.facts import build_rows
    from fab.guardrails import FactIndex
    return FactIndex(build_rows())


@pytest.mark.parametrize("answer", [
    "سعر الفائدة الثابت على قرض الوديعة الثابتة يبدأ من 4.74% [1]", "تبدأ الفائدة ابتداءً من 4.74% [1]", "الفائدة تبدأ من 4.74% لقرض الوديعة الثابتة [1]",
    "Fixed Deposit Loan par fixed rate 4.74% se shuru hota hai [1]", "Fixed Deposit Loan ka rate kam se kam 4.74% hai [1]", "फिक्स्ड डिपॉजिट लोन की दर 4.74% से शुरू होती है [1]",
    "The Fixed Deposit Loan has fixed rates starting from 4.74% [1]"])
def test_a_starting_rate_with_a_qualifier_in_any_language_is_allowed(fact_index, answer):
    from fab.guardrails import check_answer
    r = check_answer(answer, fact_index)
    assert "starting_rate_not_qualified" not in {v["code"] for v in r.violations}, r.violations


@pytest.mark.parametrize("answer", [
    "سعر الفائدة على قرض الوديعة الثابتة 4.74% [1]", "Fixed Deposit Loan ka rate 4.74% hai [1]", "फिक्स्ड डिपॉजिट लोन की दर 4.74% है [1]", "The Fixed Deposit Loan fixed rate is 4.74% [1]"])
def test_a_starting_rate_with_no_qualifier_is_still_blocked_in_every_language(fact_index, answer):
    from fab.guardrails import check_answer
    assert "starting_rate_not_qualified" in {v["code"] for v in check_answer(answer, fact_index).violations}
