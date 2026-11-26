"""Retrieval v2 core: BM25, filters, rewriting invariants, parent-child chunks, fusion, corrective pass, reranking. Fast: a fake embedder, no model download."""
import pytest

from fab.bench.corpus import MANIFEST, build_corpus
from fab.ingest import extract_any
from fab.ingest.chunker import build_chunks, looks_like_header
from fab.rag.bm25 import BM25, tokens
from fab.rag.index import ChunkIndex, norm_date
from fab.rag.retriever import RagRetriever, rrf
from fab.rag.rewrite import check_invariants, negations, numbers, rewrite
from fab.rag.types import Filter, RagConfig
from tests.libhelpers import FakeEmbedder


@pytest.fixture(scope="module")
def corpus_dir(tmp_path_factory):
    return build_corpus(tmp_path_factory.mktemp("corpus"))


@pytest.fixture(scope="module")
def emb():
    return FakeEmbedder()


def _index(corpus_dir, emb, keys):
    import numpy as np
    parts = []
    for m in MANIFEST:
        if m["key"] not in keys:
            continue
        ex = extract_any(corpus_dir / m["file"], m["fmt"])
        ch, par = build_chunks(dict(document_id=m["key"], version=m["version"], family=m["family"], effective_date=m["effective_date"], title=m["title"]), ex)
        parts.append(ChunkIndex(ch, par, emb.encode_passages([c["text"] for c in ch]) if ch else np.zeros((0, 256), dtype="float32")))
    return ChunkIndex.combine(parts)


CARDS = ("acme-card-terms-v1", "acme-card-terms-v2", "acme-savings-rates")


# ------------------------------------------------------------------ BM25
def test_bm25_finds_exact_figures_and_respects_the_mask():
    docs = ["Annual fee AED 600 Gold", "Annual fee AED 700 Gold", "Monthly fee AED 129"]
    bm = BM25(docs)
    s = bm.scores("AED 700")
    assert int(s.argmax()) == 1
    import numpy as np
    assert int(bm.scores("AED 700", np.array([True, False, True])).argmax()) != 1


def test_tokens_normalise_digits_and_arabic_spelling_and_keep_figures_whole():
    assert "1.05" in tokens("The fee is 1.05%")
    assert tokens("الرسوم السنوية") == tokens("الرسوم السنويه")           # ta marbuta / ha unified
    assert tokens("رسوم ٣٥٠") == tokens("رسوم 350")                       # Arabic-Indic digits


# ------------------------------------------------------------------ rewriting (controlled)
def test_rewrite_keeps_the_original_and_checks_invariants():
    rw = rewrite("What is the late fee? It is NOT AED 100")
    assert rw.variants[0].kind == "original" and rw.variants[0].text.startswith("What is the late fee")
    assert rw.negated is True
    assert numbers("fee is 1,050 or 2.5%") == {"1050", "2.5"}
    assert negations("I do not want it, nahi chahiye") >= {"not", "nahi"}


def test_a_variant_that_drops_a_number_a_negation_or_a_product_is_rejected():
    assert "number_lost" in check_invariants("loan of 100000 AED", "loan of AED", "normalised")
    assert "negation_lost" in check_invariants("this is not guaranteed", "this is guaranteed", "normalised")
    assert "product_lost" in check_invariants("Fixed Deposit Loan fee", "loan fee", "normalised")
    assert check_invariants("Fee of 5%", "fee of 5%", "normalised") == []


def test_rewriting_can_be_switched_off():
    rw = rewrite("late fee kitni hai", enabled=False)
    assert [v.kind for v in rw.variants] == ["original"]


# ------------------------------------------------------------------ chunks: parent = whole row, child = one cell with its context
def test_table_rows_become_parents_and_cells_become_children_with_provenance(corpus_dir):
    ex = extract_any(corpus_dir / "acme_card_terms_v1.md", "md")
    ch, par = build_chunks(dict(document_id="d1", version="1.0", family="cards", effective_date="2025-01-01", title="Acme Card Terms"), ex)
    row = next(p for p in par.values() if p["row_label"] == "Annual fee")
    assert "Classic: AED 300" in row["text"] and "Gold: AED 600" in row["text"] and "Platinum: AED 1,200" in row["text"]     # columns stay together
    kids = [c for c in ch if c["parent_id"] == next(k for k, v in par.items() if v is row)]
    assert {c["column"] for c in kids} == {"Classic", "Gold", "Platinum"}
    gold = next(c for c in kids if c["column"] == "Gold")
    assert "Annual fee" in gold["text"] and "AED 600" in gold["text"] and gold["products"] == ["gold"]
    assert gold["document_id"] == "d1" and gold["version"] == "1.0" and gold["effective_date"] == "2025-01-01" and gold["section"].endswith("Fees")
    assert "table row" in row["locator"]


def test_header_detection():
    assert looks_like_header(["Fee", "Classic", "Gold"]) and not looks_like_header(["Annual fee", "AED 300", "AED 600"])


# ------------------------------------------------------------------ extractors, one per format
@pytest.mark.parametrize("file,fmt,needle", [
    ("acme_card_terms_v1.md", "md", "AED 600"), ("acme_card_terms_v2.docx", "docx", "AED 700"), ("acme_savings_rates.xlsx", "xlsx", "1.80%"),
    ("acme_branches.csv", "csv", "09:00-17:00"), ("acme_complaints.html", "html", "15 business days"), ("acme_loan_brochure.pdf", "pdf", "AED 500,000")])
def test_every_format_extracts_text_with_tables(corpus_dir, file, fmt, needle):
    ex = extract_any(corpus_dir / file, fmt)
    blob = " ".join(p["text"] + " " + " ".join(" ".join(r) for t in p["tables"] for r in t["rows"]) for p in ex["pages"])
    assert needle in blob and ex["format"] == fmt and ex["pages"][0]["locator"]


def test_html_ignores_navigation_scripts_and_footers(corpus_dir):
    ex = extract_any(corpus_dir / "acme_complaints.html", "html")
    blob = " ".join(p["text"] for p in ex["pages"])
    assert "Copyright" not in blob and "Home | Products" not in blob and "color:red" not in blob and ex["title"] == "Acme Complaints Policy"


def test_xlsx_sheets_are_sections_with_a_header_row(corpus_dir):
    ex = extract_any(corpus_dir / "acme_savings_rates.xlsx", "xlsx")
    assert [p["locator"] for p in ex["pages"]] == ["Sheet Savings", "Sheet Fees"]
    assert ex["pages"][0]["tables"][0]["rows"][0] == ["Tier", "Balance up to", "Annual rate"]


def test_format_detection_rejects_renamed_and_unknown_files():
    from fab.ingest import IngestError, detect_format
    assert detect_format("a.CSV", b"a,b\n1,2") == "csv"
    for name, data in (("x.pdf", b"not a pdf"), ("x.docx", b"plain text"), ("x.exe", b"MZ"), ("x.txt", b"a\x00b")):
        with pytest.raises(IngestError):
            detect_format(name, data)


def test_scanned_pdf_without_ocr_is_reported_not_silently_skipped(corpus_dir):
    from fab.ingest import IngestError
    with pytest.raises(IngestError) as e:
        extract_any(corpus_dir / "acme_scanned_notice.pdf", "pdf", ocr=False)
    assert e.value.code == "no_text" and "scanned" in e.value.message.lower() or "OCR" in e.value.message


# ------------------------------------------------------------------ filters: hard (document, version, family, as-of date) and soft (product)
def test_hard_filters_are_masks_applied_before_ranking(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    docs = lambda f: {c["document_id"] for c, m in zip(ix.children, ix.mask(f)) if m}   # noqa: E731
    assert docs(Filter(versions=("1.0",))) == {"acme-card-terms-v1", "acme-savings-rates"}
    assert docs(Filter(document_ids=("acme-card-terms-v2",))) == {"acme-card-terms-v2"}
    assert docs(Filter(families=("acme-card-terms",), effective_on="2025-06-01")) == {"acme-card-terms-v1"}         # the version in force then
    assert docs(Filter(families=("acme-card-terms",), effective_on="2026-06-01")) == {"acme-card-terms-v2"}
    assert docs(Filter(effective_on="2024-01-01")) == set()                                                          # nothing was in force yet


def test_soft_product_filter_keeps_the_asked_column_and_document_wide_rows(corpus_dir, emb):
    ix = _index(corpus_dir, emb, ("acme-card-terms-v2",))
    kept = {c["column"] for c, m in zip(ix.children, ix.mask(Filter(products=("gold",)))) if m and c["column"]}
    assert kept == {"Gold"}
    assert ix.detect_products("What is the foreign currency fee for the Platinum card?") == ("platinum",)
    assert ix.detect_products("What is the fee?") == ()


def test_norm_date():
    assert norm_date("2026-11") == "2026-11-01" and norm_date("2026") == "2026-01-01" and norm_date("") == ""


# ------------------------------------------------------------------ retriever
def test_rrf_rewards_items_that_both_rankings_like():
    out = [p for p, _ in rrf([["a", "b", "c"], ["c", "a", "d"]])]
    assert out[0] == "a" and set(out) == {"a", "b", "c", "d"}


def test_version_isolation_through_the_retriever(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    r = RagRetriever(ix, emb, None, RagConfig(rerank=False))
    v1 = r.search("annual fee Gold card", 5, (), Filter(versions=("1.0",), families=("acme-card-terms",)))
    assert v1.evidence and all(e.document_version == "1.0" and e.document_id == "acme-card-terms-v1" for e in v1.evidence)
    assert "AED 600" in v1.evidence[0].text and "AED 700" not in " ".join(e.text for e in v1.evidence)
    v2 = r.search("annual fee Gold card", 5, (), Filter(effective_on="2026-11-25", families=("acme-card-terms",)))
    assert v2.evidence[0].document_id == "acme-card-terms-v2" and "AED 700" in v2.evidence[0].text


def test_evidence_carries_provenance(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    e = RagRetriever(ix, emb, None, RagConfig(rerank=False)).search("cheque book fee Gold tier free", 3).evidence[0]
    assert e.document_id == "acme-savings-rates" and e.locator.startswith("Sheet Fees") and e.row_label == "Cheque book (25 leaves)" and e.effective_date == "2026-01-01"


class FakeReranker:
    name = "fake"

    def __init__(self, favourite):
        self.favourite, self.calls = favourite, 0

    def score(self, query, texts):
        self.calls += 1
        return [1.0 if self.favourite in t else 0.0 for t in texts]


def test_reranker_reorders_the_candidates_and_is_called_once_per_pass(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    base = RagRetriever(ix, emb, None, RagConfig(rerank=False, corrective=False)).search("annual fee", 5).evidence
    fav = base[-1].text.split(":")[0]
    rr = FakeReranker(base[-1].text[:30])
    out = RagRetriever(ix, emb, rr, RagConfig(rerank=True, corrective=False)).search("annual fee", 5)
    assert out.evidence[0].text[:30] == base[-1].text[:30] and rr.calls == 1 and fav


def test_corrective_pass_relaxes_only_soft_filters(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    r = RagRetriever(ix, emb, None, RagConfig(rerank=False, min_dense_similarity=0.99))        # impossible threshold: every first pass is "insufficient"
    res = r.search("annual fee for the Gold card", 5, (), Filter(versions=("2.0",), products=("gold",)))
    assert res.covered is False                                         # still insufficient after the corrective pass -> abstain
    t = res.trace
    assert [s["corrective"] for s in t["stages"]] == [False, True] and t["corrective"]["relaxed"] is True
    assert all(e.document_version == "2.0" for e in res.evidence)       # the HARD version filter was never relaxed


def test_no_threshold_means_no_abstention_on_score_alone(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    res = RagRetriever(ix, emb, None, RagConfig(rerank=False)).search("zzz qqq unknown words", 5)
    assert res.trace["sufficiency"]["reason"] == "no_threshold_configured"


def test_a_hard_filter_that_matches_nothing_returns_nothing_and_is_not_relaxed(corpus_dir, emb):
    ix = _index(corpus_dir, emb, CARDS)
    res = RagRetriever(ix, emb, None, RagConfig(rerank=False)).search("annual fee", 5, (), Filter(versions=("9.9",)))
    assert res.evidence == [] and res.covered is False


def test_the_original_question_is_always_searched_by_exact_words(corpus_dir, emb):
    """Found by the benchmark: a Hinglish question whose glossary terms replaced the question lost the plan name. The original must stay in the exact-word search."""
    ix = _index(corpus_dir, emb, ("acme-complaints", "acme-branches"))
    res = RagRetriever(ix, emb, None, RagConfig(dense=False, rerank=False)).search("Marina branch ke weekday ke ghante kya hain?", 3)      # exact words only
    assert res.evidence[0].document_id == "acme-branches" and "Marina" in res.evidence[0].text
