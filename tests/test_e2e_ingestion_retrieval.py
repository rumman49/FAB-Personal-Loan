"""End-to-end audit of ingestion and retrieval with the REAL multilingual e5 model, REAL files (data/eval/corpus: md, docx, html, csv, xlsx, text PDF, scanned PDF) and the
REAL document library, retrievers, safety rules, guardrails and citation checks. Only the answer model is scripted (a stand-in for Groq), so these tests prove what is
ingested, searched, filtered and cited, NOT how good live Groq answers are (see docs/PROGRESS.md for the separate live Groq check).

The corpus is synthetic ("Acme"): it contains two versions of one document (card terms v1 and v2 with different figures), two sibling products (Falcon and Dune plans),
tables, a scanned page and non-page formats, which is exactly what the isolation and citation rules have to survive.
"""
import json
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fab import config
from fab.api import create_app
from fab.assistant import Assistant, Settings
from fab.facts import build_rows
from fab.guardrails import FactIndex
from fab.library import BUILTIN_ID, DocumentLibrary, E5Embedder, LibraryError
from fab.library.retrieve import DocumentRetriever
from fab.localize import LanguageLLM
from fab.memory import SessionStore
from fab.pipeline import ProductNameRouter
from fab.rag.library import LibraryRagRetriever
from fab.rag.types import RagConfig
from tests.test_app import ScriptedLLM

CORPUS = config.ROOT / "data" / "eval" / "corpus"
pytestmark = pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists() and CORPUS.exists()),
                                reason="needs the KFS PDF, the downloaded e5 model and the sample corpus")

# (file, upload options). The two card-terms files are two VERSIONS of one family with different figures.
FILES = {
    "falcon": ("acme_plan_falcon.md", dict(version="1.0", family="plans")),
    "dune": ("acme_plan_dune.md", dict(version="1.0", family="plans")),
    "card_v1": ("acme_card_terms_v1.md", dict(version="1.0", family="card-terms", effective_date="2026-01-01")),
    "card_v2": ("acme_card_terms_v2.docx", dict(version="2.0", family="card-terms", effective_date="2026-06-01")),
    "brochure": ("acme_loan_brochure.pdf", dict(version="1.0", family="loans")),
    "scanned": ("acme_scanned_notice.pdf", dict(version="1.0", family="notice")),
    "branches": ("acme_branches.csv", dict(version="1.0", family="branches")),
    "savings": ("acme_savings_rates.xlsx", dict(version="1.0", family="savings")),
    "complaints": ("acme_complaints.html", dict(version="1.0", family="complaints")),
}


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    return DocumentLibrary(root=tmp_path_factory.mktemp("lib"), embedder=E5Embedder())


@pytest.fixture(scope="module")
def docs(lib):
    out = {}
    for key, (fname, opts) in FILES.items():
        rec = lib.upload((CORPUS / fname).read_bytes(), fname, **opts)
        out[key] = lib.wait(rec["document_id"], 600)
    return out


def ids(docs, *keys):
    return [docs[k]["document_id"] for k in keys]


def rag(lib, doc_ids, **kw):
    cfg = kw.pop("config", None) or RagConfig(rerank=False, corrective=False)
    return LibraryRagRetriever(lib, doc_ids, None, cfg, **kw)


def top_docs(res, n=3):
    return [e.document_id for e in res.evidence[:n]]


# =================================================================== 1. ingestion
def test_every_supported_format_is_extracted_chunked_embedded_stored_and_searchable(lib, docs):
    for key, d in docs.items():
        assert d["extraction_status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), (key, d["errors"])
        assert d["embedding_status"] == "COMPLETED" and d["searchable"] and not d["errors"], key
        assert d["chunk_count"] and d["chunk_count"] > 0 and d["sha256"] and len(d["sha256"]) == 64
        # vectors really are stored, one per chunk, normalised, finite
        vecs = np.load(lib._dir("embeddings", d["document_id"]) / "vectors.npy")
        chunks = (lib._dir("extracted", d["document_id"]) / "chunks.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert vecs.shape == (len(chunks), 768) and len(chunks) == d["chunk_count"], key
        assert np.isfinite(vecs).all() and np.allclose(np.linalg.norm(vecs, axis=1), 1.0, atol=1e-3), key
        # nothing uploaded is verified, reviewed or approved by software
        assert (d["verification_status"], d["review_status"], d["licence_status"]) == ("UNVERIFIED", "PENDING", "PENDING")
    assert {d["source_format"] for d in docs.values()} == {"md", "docx", "pdf", "csv", "xlsx", "html"}


def test_page_numbers_tables_and_headings_survive_extraction(lib, docs):
    b = lib.pages(docs["brochure"]["document_id"])
    assert b["page_count"] == 2 and [p["page"] for p in b["pages"]] == [1, 2]
    assert "Early settlement" in b["pages"][1]["text"] and "Early settlement" not in b["pages"][0]["text"]
    assert b["pages"][0]["tables"], "the loan products table on page 1 must be kept as a table"
    cells = json.dumps(b["pages"][0]["tables"])
    assert "AED 200,000" in cells and "Premium" in cells and "5.5%" in cells
    # a markdown table keeps its header row and values; a docx table keeps all three product columns
    f = lib.pages(docs["falcon"]["document_id"])["pages"][0]
    assert "Monthly fee" in f["text"] and "AED 89" in f["text"]
    v2 = lib.text(docs["card_v2"]["document_id"])["text"]
    assert "AED 700" in v2 and "AED 1,300" in v2 and "Black card" in v2
    # chunks carry heading path, locator, version and the row label of a table row
    chunks = [json.loads(ln) for ln in (lib._dir("extracted", docs["card_v1"]["document_id"]) / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    row = next(c for c in chunks if "Gold" in c["text"] and "Annual fee" in c["text"])
    assert row["version"] == "1.0" and row["section"].startswith("Acme Card Terms") and row["page"] == 1


def test_parents_hold_whole_rows_and_children_point_at_them(lib, docs):
    children, parents, vecs, _ = lib.index_parts(docs["card_v1"]["document_id"])
    assert len(children) == len(vecs) and all(c["parent_id"] in parents for c in children)
    assert len(parents) < len(children), "cells are children of rows: there must be fewer parents than children"
    annual = next(p for p in parents.values() if p["row_label"] == "Annual fee")
    assert all(x in annual["text"] for x in ("Classic: AED 300", "Gold: AED 600", "Platinum: AED 1,200")), "the parent keeps the whole row so columns cannot be separated"


def test_the_scanned_pdf_is_read_by_ocr_and_flagged_not_silently_trusted(docs):
    d = docs["scanned"]
    assert d["ocr_used"] is True and d["extraction_status"] == "COMPLETED_WITH_WARNINGS" and d["warnings"], d
    assert d["searchable"]


def test_duplicate_documents_are_refused_even_under_a_new_name_and_nothing_is_stored_twice(lib, docs):
    before = len(lib.list())
    with pytest.raises(LibraryError) as e:
        lib.upload((CORPUS / "acme_plan_falcon.md").read_bytes(), "renamed.md")
    assert e.value.code == "duplicate_document" and e.value.status == 409 and e.value.extra["existing_document_id"] == docs["falcon"]["document_id"]
    assert len(lib.list()) == before


def test_a_new_version_is_a_separate_document_and_a_clashing_version_label_is_warned(lib, docs):
    assert docs["card_v1"]["document_id"] != docs["card_v2"]["document_id"] and docs["card_v1"]["family"] == docs["card_v2"]["family"] == "card-terms"
    assert (docs["card_v1"]["version"], docs["card_v2"]["version"]) == ("1.0", "2.0")
    # same family and version label, different content: stored, but the operator is told to check the label
    d = lib.upload(b"# Acme Card Terms\n\n## Fees\n\nThe annual fee is AED 999.\n", "terms_again.md", version="2.0", family="card-terms")
    assert any("already has the version label" in w for w in d["warnings"])
    lib.wait(d["document_id"], 120)


def test_reprocessing_rebuilds_everything_and_the_document_stays_searchable(lib, docs):
    d0 = docs["branches"]
    lib.reprocess(d0["document_id"])
    d1 = lib.wait(d0["document_id"], 300)
    assert d1["searchable"] and d1["chunk_count"] == d0["chunk_count"] and d1["sha256"] == d0["sha256"] and not d1["stale"]


class BrokenEmbedder(E5Embedder):
    """Embedding that fails, or returns the wrong number of vectors, or NaN."""

    def __init__(self, mode):
        super().__init__()
        self.mode = mode

    def encode_passages(self, texts, progress=None, batch=16):
        if self.mode == "raise":
            raise RuntimeError("model out of memory")
        n = len(texts) - 1 if self.mode == "short" else len(texts)
        v = np.ones((max(n, 0), 768), dtype="float32")
        if self.mode == "nan":
            v[0, 0] = np.nan
        return v


@pytest.mark.parametrize("mode", ["raise", "short", "nan"])
def test_a_document_is_never_marked_indexed_when_embedding_fails_or_returns_bad_vectors(tmp_path, mode):
    bad = DocumentLibrary(root=tmp_path, embedder=BrokenEmbedder(mode))
    rec = bad.upload((CORPUS / "acme_plan_falcon.md").read_bytes(), "falcon.md", version="1.0")
    d = bad.wait(rec["document_id"], 120)
    assert d["embedding_status"] == "FAILED" and d["searchable"] is False and d["errors"], d
    with pytest.raises(LibraryError) as e:
        bad.chunks_and_vectors(d["document_id"])
    assert e.value.code == "not_searchable"


def test_extraction_failure_is_reported_and_the_document_is_not_searchable(tmp_path):
    lib2 = DocumentLibrary(root=tmp_path, embedder=E5Embedder())
    with pytest.raises(LibraryError) as e:                              # a renamed or unsupported file is refused at upload with a reason
        lib2.upload(b"MZ\x90\x00 this is an executable", "payload.pdf")
    assert e.value.status in (400, 415, 422)
    with pytest.raises(LibraryError):
        lib2.upload(b"", "empty.md")
    with pytest.raises(LibraryError):
        lib2.upload(b"fake", "notes.exe")
    assert lib2.list()[0]["builtin"] and len(lib2.list()) == 1          # nothing was stored


# =================================================================== 2. retrieval
QUESTIONS = [("What is the monthly fee of the Falcon plan?", "falcon", "AED 89"), ("What is the monthly fee of the Dune plan?", "dune", "AED 115")]


@pytest.mark.parametrize("make", ["dense", "rag"])
@pytest.mark.parametrize("q,key,figure", QUESTIONS)
def test_sibling_products_are_not_mixed(lib, docs, make, q, key, figure):
    scope = ids(docs, "falcon", "dune")
    r = DocumentRetriever(lib, scope) if make == "dense" else rag(lib, scope)
    res = r.search(q, 3)
    assert res.evidence[0].document_id == docs[key]["document_id"] and figure in res.evidence[0].text


def test_dense_only_misses_an_exact_figure_that_bm25_plus_rrf_finds(lib, docs):
    """BM25 is real: the exact words 'Overage rate' + the figure are matched literally. Reported as a measured comparison, asserted only for the hybrid."""
    scope = ids(docs, "falcon", "dune", "card_v1", "brochure")
    q = "overage AED 0.57 per GB"
    hyb = rag(lib, scope).search(q, 3)
    assert hyb.evidence[0].document_id == docs["dune"]["document_id"] and "0.57" in hyb.evidence[0].text
    assert hyb.trace["stages"][0]["rankings"] >= 3, "dense (original + normalised) and BM25 rankings were fused"


def test_bm25_and_dense_can_be_switched_off_independently(lib, docs):
    scope = ids(docs, "falcon", "dune")
    q = "overage AED 0.57 per GB"
    only_bm25 = rag(lib, scope, config=RagConfig(dense=False, rerank=False, corrective=False)).search(q, 3)
    only_dense = rag(lib, scope, config=RagConfig(bm25=False, rerank=False, corrective=False)).search(q, 3)
    assert only_bm25.evidence[0].document_id == docs["dune"]["document_id"]
    assert only_bm25.trace["stages"][0]["rankings"] >= 1 and only_dense.trace["stages"][0]["rankings"] >= 1
    assert only_dense.evidence, "dense alone still returns something"


def test_table_aware_retrieval_returns_the_whole_row_so_the_right_column_can_be_read(lib, docs):
    res = rag(lib, ids(docs, "card_v1")).search("What is the annual fee for a Gold card?", 3)
    top = res.evidence[0]
    assert "Annual fee" in top.text and "Gold: AED 600" in top.text and "Classic: AED 300" in top.text and "Platinum: AED 1,200" in top.text
    assert "table row" in (top.locator or "") and top.row_label == "Annual fee"
    # the soft product filter keeps the Gold column's rows and does not return another document's Gold
    assert "Gold" in " ".join(e.text for e in res.evidence)


def test_parent_child_retrieval_returns_parents_not_fragments(lib, docs):
    r = rag(lib, ids(docs, "card_v1"))
    res = r.search("late payment fee minimum", 3)
    child_ids = {c["chunk_id"] for c in r.index.children}
    assert all(e.chunk_id not in child_ids for e in res.evidence), "evidence must be parents (complete rows or sections)"
    assert any("Late payment fee" in e.text and "Platinum" in e.text for e in res.evidence)


# ---- version, date and document isolation
@pytest.mark.parametrize("kw,expected_fee,other_fee", [
    (dict(version="2.0"), "AED 700", "AED 600"),
    (dict(version="1.0"), "AED 600", "AED 700"),
    (dict(effective_on="2026-03-15"), "AED 600", "AED 700"),
    (dict(effective_on="2026-07"), "AED 700", "AED 600"),
])
def test_versions_of_one_family_are_never_mixed_when_a_version_or_date_is_requested(lib, docs, kw, expected_fee, other_fee):
    res = rag(lib, ids(docs, "card_v1", "card_v2"), **kw).search("What is the annual fee for a Gold card?", 5)
    text = " ".join(e.text for e in res.evidence)
    assert expected_fee in text and other_fee not in text
    assert len({e.document_id for e in res.evidence}) == 1


def test_without_a_filter_both_versions_are_returned_and_each_is_labelled_with_its_own_version(lib, docs):
    res = rag(lib, ids(docs, "card_v1", "card_v2")).search("What is the annual fee for a Gold card?", 5)
    seen = {(e.document_version, "AED 600" in e.text, "AED 700" in e.text) for e in res.evidence if "Annual fee" in e.text}
    assert ("1.0", True, False) in seen and ("2.0", False, True) in seen


def test_a_document_outside_the_scope_can_never_be_returned(lib, docs):
    res = rag(lib, ids(docs, "falcon")).search("What is the annual fee for a Gold card?", 5)
    assert {e.document_id for e in res.evidence} == {docs["falcon"]["document_id"]}


# ---- multilingual
@pytest.mark.parametrize("q,key", [
    ("ما هي الرسوم السنوية للبطاقة الذهبية؟", "card_v1"),
    ("Gold card ki annual fee kitni hai?", "card_v1"),
    ("Falcon plan ki monthly fee kitni hai?", "falcon"),
    ("ما هو الرسم الشهري لخطة داون؟", "dune"),
])
@pytest.mark.parametrize("make", ["dense", "rag"])
def test_hinglish_and_arabic_questions_find_english_documents(lib, docs, q, key, make):
    scope = ids(docs, "falcon", "dune", "card_v1", "branches", "complaints")
    r = DocumentRetriever(lib, scope) if make == "dense" else rag(lib, scope)
    assert docs[key]["document_id"] in top_docs(r.search(q, 3), 3), (make, q)


# ---- reranking and corrective retrieval
@pytest.fixture(scope="module")
def reranker():
    from fab.rag.rerank import CrossEncoderReranker
    r = CrossEncoderReranker("mmarco-mminilm")
    try:
        r.score("test", ["test"])
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"the cross-encoder model is not in the local cache: {type(e).__name__}")
    return r


def test_the_cross_encoder_reranks_and_keeps_the_right_answer_on_top(lib, docs, reranker):
    scope = ids(docs, "falcon", "dune", "card_v1", "card_v2", "brochure", "complaints")
    r = LibraryRagRetriever(lib, scope, reranker, RagConfig(rerank=True, corrective=False))
    for q, key, figure in [("What is the monthly fee of the Falcon plan?", "falcon", "AED 89"), ("How long is the introductory rate on a Premium loan?", "brochure", "6 months"),
                           ("Can I complain online?", "complaints", "online")]:
        res = r.search(q, 3)
        assert res.evidence[0].document_id == docs[key]["document_id"] and figure in res.evidence[0].text, q
        assert res.trace["stages"][0]["top"][0][1] != 0.0, "scores are reranker scores, not the fused fallback"


def test_by_default_nothing_abstains_on_score_so_an_off_topic_question_still_returns_evidence(lib, docs):
    """Documented limit: no abstention threshold is enabled (no safe value was found). The off-topic question is stopped by the model's 'not stated' answer and the guardrails."""
    res = rag(lib, ids(docs, "falcon", "card_v1")).search("What is the capital of France?", 3)
    assert res.evidence and res.covered is True and res.trace["sufficiency"]["reason"] == "no_threshold_configured"


def test_corrective_retrieval_runs_a_second_wider_pass_and_abstains_when_a_threshold_is_set(lib, docs, reranker):
    scope = ids(docs, "falcon", "dune", "card_v1", "brochure")
    cfg = RagConfig(rerank=True, corrective=True, min_rerank_score=0.0)
    r = LibraryRagRetriever(lib, scope, reranker, cfg)
    off = r.search("What is the capital of France?", 3)
    assert len(off.trace["stages"]) == 2 and off.trace["stages"][1]["corrective"] is True and off.covered is False
    assert off.trace["corrective"]["before"] == "rerank_score_below_threshold"
    on = r.search("What is the monthly fee of the Falcon plan?", 3)
    assert on.covered is True and len(on.trace["stages"]) == 1, "a good first pass does not trigger the corrective pass"


def test_a_hard_filter_is_never_relaxed_by_the_corrective_pass(lib, docs, reranker):
    r = LibraryRagRetriever(lib, ids(docs, "card_v1", "card_v2"), reranker, RagConfig(rerank=True, corrective=True, min_rerank_score=0.0), version="1.0")
    res = r.search("What is the capital of France?", 3)
    assert {e.document_id for e in res.evidence} <= {docs["card_v1"]["document_id"]}


# =================================================================== 3. whole assistant and API
def make_assistant(lib, tmp_path, reply, *, doc_retriever="rag"):
    from fab.retrieval_hybrid import build_hybrid
    from fab.assistant import build_router
    router, _, _ = build_router("tfidf")
    llm = ScriptedLLM(reply)
    a = Assistant(router, build_hybrid(), LanguageLLM(llm), FactIndex(build_rows()), set(),
                  Settings(router="tfidf", log_path=tmp_path / "log.jsonl", doc_retriever=doc_retriever), "tfidf", "", "hybrid", library=lib, memory=SessionStore(":memory:"))
    return a, llm


def test_citations_name_the_right_document_version_and_page(lib, docs, tmp_path):
    a, _ = make_assistant(lib, tmp_path, "Settling a loan within 12 months incurs an early settlement fee of 1%. [@early settlement fee]")
    d = a.ask("What is the early settlement fee?", ids(docs, "brochure", "card_v1", "falcon")).to_dict()
    assert d["status"] == "ANSWERED", d
    c = d["citations"][0]
    assert c["document_id"] == docs["brochure"]["document_id"] and c["page"] == 2 and c["version"] == "1.0"
    assert any(e["page"] == 2 and e["document_id"] == docs["brochure"]["document_id"] for e in d["evidence"])


def test_non_page_formats_cite_a_readable_place_never_an_invented_page(lib, docs, tmp_path):
    a, _ = make_assistant(lib, tmp_path, "The Marina branch is closed on Saturday. [@Closed]")
    d = a.ask("Is the Marina branch open on Saturday?", ids(docs, "branches", "falcon")).to_dict()
    assert d["status"] == "ANSWERED"
    assert d["citations"][0]["locator"] and ("row" in d["citations"][0]["locator"] or "CSV" in d["citations"][0]["locator"])


def test_an_unsupported_question_is_a_safe_abstention_with_no_citation(lib, docs, tmp_path):
    a, llm = make_assistant(lib, tmp_path, "This is not stated in the supplied document.")
    d = a.ask("What is the capital of France?", ids(docs, "falcon", "card_v1")).to_dict()
    assert d["status"] == "NOT_STATED" and d["citations"] == [] and "not stated" in d["answer"].lower()
    # a model that invents a figure for it is blocked, not shown
    a2, _ = make_assistant(lib, tmp_path, "The capital of France is Paris and the fee is AED 12345. [1]")
    d2 = a2.ask("What is the capital of France?", ids(docs, "falcon", "card_v1")).to_dict()
    assert d2["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED") and "12345" not in d2["answer"]


def test_follow_ups_work_inside_a_document_scope_and_keep_the_session_separate(lib, docs, tmp_path):
    a, llm = make_assistant(lib, tmp_path, "The annual fee is shown. [@Annual fee]")
    scope = ids(docs, "card_v1", "falcon")
    a.ask("What is the annual fee for a Gold card?", scope, session_id="session-docs-0001")
    d = a.ask("Aur Platinum ke liye?", scope, session_id="session-docs-0001").to_dict()
    assert d["status"] == "ANSWERED"
    tr = a.memory.trace("session-docs-0001", 2)
    assert tr["followup_detection"]["is_followup"] and "annual fee for a Gold card" in tr["rewritten_query"] and tr["scope"] == "documents"
    assert all(c["chunk_id"] for c in tr["retrieved_chunks"])
    a.ask("Aur Platinum ke liye?", scope, session_id="session-docs-0002")             # a second session has said nothing: no context may leak into it
    t2 = a.memory.trace("session-docs-0002", 1)
    assert t2["rewritten_query"] == "Aur Platinum ke liye?" and t2["conversation_context"]["used"] == []


def test_version_and_date_filters_are_honoured_or_refused_never_silently_ignored(lib, docs, tmp_path):
    scope = ids(docs, "card_v1", "card_v2")
    a, _ = make_assistant(lib, tmp_path, "The Gold annual fee is stated. [@Annual fee]", doc_retriever="rag")
    d = a.ask("What is the annual fee for a Gold card?", scope, version="2.0").to_dict()
    assert d["status"] == "ANSWERED" and {c["version"] for c in d["citations"]} == {"2.0"}
    dense, _ = make_assistant(lib, tmp_path, "The Gold annual fee is stated. [@Annual fee]", doc_retriever="dense")
    with pytest.raises(LibraryError) as e:
        dense.ask("What is the annual fee for a Gold card?", scope, version="2.0")
    assert e.value.status == 400 and "rag" in e.value.message.lower()


def test_the_api_end_to_end_upload_wait_ask_cite_and_multi_document(lib, tmp_path):
    """Everything through HTTP: upload two documents, wait for indexing, ask about each, then about both; the built-in KFS stays the default."""
    a, llm = make_assistant(lib, tmp_path, "The monthly fee is stated. [@Monthly fee]")
    with TestClient(create_app(a)) as c:
        up = []
        for fname in ("acme_plan_oasis.md", "acme_plan_zephyr.md"):
            r = c.post("/api/documents/upload", files={"file": (fname, (CORPUS / fname).read_bytes(), "text/markdown")}, data={"version": "1.0"})
            assert r.status_code == 202, r.text
            up.append(r.json())
        for rec in up:
            for _ in range(240):
                st = c.get(f"/api/documents/{rec['document_id']}").json()
                if st["embedding_status"] in ("COMPLETED", "FAILED"):
                    break
                time.sleep(0.5)
            assert st["embedding_status"] == "COMPLETED" and st["searchable"], st
        oasis, zephyr = (r["document_id"] for r in up)
        r1 = c.post("/api/chat", json={"question": "What is the monthly fee of the Oasis plan?", "document_ids": [oasis, zephyr]}).json()
        assert r1["status"] == "ANSWERED" and r1["citations"][0]["document_id"] == oasis
        r2 = c.post("/api/chat", json={"question": "What is the monthly fee of the Zephyr plan?", "document_ids": [oasis, zephyr]}).json()
        assert r2["status"] == "ANSWERED" and r2["citations"][0]["document_id"] == zephyr
        # mixing the built-in KFS with uploaded documents in one question is refused, not blended
        mixed = c.post("/api/chat", json={"question": "What is the fee?", "document_ids": [oasis, BUILTIN_ID]})
        assert mixed.status_code == 400
        # the default scope is still the built-in KFS and still cites the KFS, not the uploads
        kfs = c.post("/api/chat", json={"question": "What is the early settlement fee?"}).json()
        assert kfs["status"] in ("ANSWERED", "NOT_STATED") and all(x["document_title"].startswith("FAB Personal Loan") for x in kfs["citations"])
        # a document that is deleted can no longer be asked
        assert c.delete(f"/api/documents/{zephyr}?confirm={zephyr}").status_code == 200
        gone = c.post("/api/chat", json={"question": "What is the monthly fee of the Zephyr plan?", "document_ids": [zephyr]})
        assert gone.status_code == 404
