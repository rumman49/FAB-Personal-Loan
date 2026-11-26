"""The benchmark must be trustworthy: ground truth is real, metrics are computed by simple rules, rate-limited calls are never counted as abstentions."""
import pytest

from fab import config, stage_b as sb
from fab.bench import answers as ans
from fab.bench.corpus import corpus_questions
from fab.bench.dataset import kfs_questions, matches, squash, validate_kfs_gold
from fab.bench.run import score_question
from fab.retrieval import Evidence

pytestmark = pytest.mark.skipif(not config.PDF_PATH.exists(), reason="PDF not found; set FAB_PDF")


def test_every_kfs_gold_item_exists_in_the_real_kfs():
    from fab.retrieval_e5 import E5Retriever
    pages, rows = sb.load()
    parents = E5Retriever._parents_with_labels(pages, rows)
    page_of = {}
    for u in sb.chunk_cell(pages, rows):
        page_of.setdefault(u["parent"], u["page"])
    assert validate_kfs_gold({k: dict(text=v["text"], page=page_of[k]) for k, v in parents.items() if k in page_of}) == []


def test_the_dataset_covers_the_required_categories_and_languages():
    cats = {c for q in kfs_questions() + corpus_questions() for c in q["category"]}
    for need in ("exact_figure", "table", "multi_product", "multi_part", "multi_page", "intro_variable", "product_isolation", "version_isolation", "unanswerable",
                 "missing_information", "ocr", "distractors"):
        assert need in cats, need
    assert {q["lang"] for q in kfs_questions()} == {"en", "hinglish", "ar"} and {q["lang"] for q in corpus_questions()} == {"en", "hinglish", "ar"}
    assert all(q["gold"] for q in kfs_questions() + corpus_questions() if q["answerable"]) and not any(q["gold"] for q in kfs_questions() + corpus_questions() if not q["answerable"])


def test_matching_checks_document_version_page_label_and_strings():
    ev = Evidence("p", "Annual fee: Gold: AED 700", 1, document_id="d2", document_version="2.0")
    g = dict(document="d2", label="Annual fee", label_mode="start", contains=["AED 700"], page=1, version="2.0")
    assert matches(g, ev)
    for bad in (dict(g, document="d1"), dict(g, version="1.0"), dict(g, page=2), dict(g, label="Monthly fee"), dict(g, contains=["AED 600"])):
        assert not matches(bad, ev)
    assert matches(dict(document="kfs", label="", contains=["x"]), Evidence("p", "X", 3))          # the KFS has no document id


def test_retrieval_metrics_are_counted_by_simple_rules():
    q = dict(gold=[dict(document="kfs", page=5, label="", label_mode="start", contains=["210"]), dict(document="kfs", page=3, label="", label_mode="start", contains=["7,000"])], product=None)
    ev = [Evidence("a", "x", 1), Evidence("b", "late 210", 5), Evidence("c", "y", 2), Evidence("d", "salary 7,000", 3)]
    s = score_question(q, ev)
    assert s["ranks"] == [2, 4] and s["recall5"] == 1.0 and s["complete5"] == 1.0 and s["mrr"] == 0.5 and s["precision5"] == 0.4
    s2 = score_question(q, ev[:3])
    assert s2["recall5"] == 0.5 and s2["complete5"] == 0.0


def _d(status="ANSWERED", answer="The fee is 1.05% and AED 525.", cites=((5, None),), reason=None, seconds=1.0):
    return dict(status=status, answer=answer, citations=[dict(page=p, document_id=i) for p, i in cites], seconds=seconds, refusal_reason=reason)


Q = dict(id="q", lang="en", category=["x"], answerable=True, question="What is the fee?", expected_figures=["1.05%", "525"], gold=[dict(document="kfs", page=5)])
NUMS = {1.05, 525.0}


def test_answer_judging_correct_citation_hallucination_and_abstention():
    j = ans.judge(Q, _d(), NUMS, lambda i: "kfs")
    assert j["correct"] and j["citation_accurate"] and j["evidence_complete"] and not j["hallucination"] and not j["false_abstain"]
    assert not ans.judge(Q, _d(answer="The fee is 1.05%."), NUMS, lambda i: "kfs")["correct"]                        # a missing figure
    assert not ans.judge(Q, _d(cites=((2, None),)), NUMS, lambda i: "kfs")["citation_accurate"]                      # wrong page
    inv = ans.judge(Q, _d(answer="The fee is 1.05% and AED 999."), NUMS, lambda i: "kfs")
    assert inv["invented_number"] and inv["hallucination"]
    assert ans.judge(Q, _d(status="NOT_STATED", answer="not stated"), NUMS, lambda i: "kfs")["false_abstain"]
    u = dict(Q, answerable=False, gold=[], expected_figures=[])
    assert ans.judge(u, _d(status="NOT_COVERED", answer="no"), NUMS, lambda i: "kfs")["abstention_correct"]
    h = ans.judge(u, _d(), NUMS, lambda i: "kfs")
    assert h["hallucination"] and not h["abstention_correct"]                                                       # answering the unanswerable


def test_rate_limited_calls_are_reported_and_excluded_from_every_rate():
    rl = ans.judge(Q, _d(status="LLM_UNAVAILABLE", reason="rate_limited", answer="x"), NUMS, lambda i: "kfs")
    ok = ans.judge(Q, _d(), NUMS, lambda i: "kfs")
    s = ans.summarise([rl, ok])
    assert s["n"] == 2 and s["rate_limited"] == 1 and s["answer_correct"] == 1.0 and s["false_abstain"] == 0.0


def test_squash_ignores_whitespace_and_case():
    assert squash("AED  5 Million") == squash("aed 5 million")
