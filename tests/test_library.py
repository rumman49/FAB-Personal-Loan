"""Document library: upload, registry, storage, extraction, embeddings, status, reprocessing, versions, safe deletion. Fast: fake embedder, generated PDFs."""
import json
import os
import stat
import threading
import time

import pytest

from fab import config
from fab.library import DocumentLibrary, LibraryError
from fab.library import core as libcore
from fab.library.registry import BUILTIN_ID
from tests.libhelpers import FakeEmbedder, encrypted_pdf, make_pdf

FEES_PDF = make_pdf([
    {"lines": ["Gold Savings Account Terms", "Version 3.1 of the terms for the Gold Savings Account."]},
    {"lines": ["Fees and charges. The monthly account fee is AED 25", "and the paper statement fee is AED 10."],
     "table": [["Fee", "Amount"], ["Late fee", "AED 50"], ["Card replacement", "AED 75"]]},
])


@pytest.fixture
def emb():
    return FakeEmbedder()


@pytest.fixture
def lib(tmp_path, emb):
    return DocumentLibrary(root=tmp_path / "library", embedder=emb)


def up(lib, data=FEES_PDF, **kw):
    kw.setdefault("version", "3.1")
    kw.setdefault("doc_type", "terms_and_conditions")
    rec = lib.upload(data, kw.pop("filename", "gold-terms.pdf"), **kw)
    return lib.wait(rec["document_id"])


# ------------------------------------------------------------------ registry, hashing, never-verified
def test_upload_registers_processes_and_reports_every_required_field(lib, emb):
    first = lib.upload(FEES_PDF, "gold-terms.pdf", doc_type="terms_and_conditions", version="3.1", date="2026-01-15", name="Gold Account Terms")
    assert first["extraction_status"] in ("QUEUED", "PROCESSING", "COMPLETED") and first["review_status"] == "PENDING"
    d = lib.wait(first["document_id"])
    import hashlib
    assert d["sha256"] == hashlib.sha256(FEES_PDF).hexdigest() and d["page_count"] == 2 and d["size_bytes"] == len(FEES_PDF)
    assert (d["name"], d["display_name"], d["doc_type"], d["version"], d["date"]) == ("gold-terms.pdf", "Gold Account Terms", "terms_and_conditions", "3.1", "2026-01-15")
    assert (d["extraction_status"], d["embedding_status"]) == ("COMPLETED", "COMPLETED") and d["searchable"] and d["chunk_count"] > 0
    assert d["processing_config"]["hash"] == emb.config_hash() and d["stale"] is False and d["builtin"] is False


def test_nothing_uploaded_is_ever_verified_reviewed_or_licence_approved(lib):
    d = up(lib)
    assert (d["verification_status"], d["review_status"], d["licence_status"]) == ("UNVERIFIED", "PENDING", "PENDING")


def test_duplicate_upload_is_refused_by_hash_even_under_another_name(lib):
    first = up(lib)
    with pytest.raises(LibraryError) as e:
        lib.upload(FEES_PDF, "renamed-copy.pdf", version="9.9")
    assert e.value.code == "duplicate_document" and e.value.status == 409 and e.value.extra["existing_document_id"] == first["document_id"]
    assert len(lib.list()) == 2                                           # the built-in KFS and the one upload


@pytest.mark.skipif(not config.PDF_PATH.exists(), reason="KFS PDF not found")
def test_uploading_the_builtin_kfs_again_is_a_duplicate(lib):
    with pytest.raises(LibraryError) as e:
        lib.upload(config.PDF_PATH.read_bytes(), "kfs-copy.pdf")
    assert e.value.code == "duplicate_document" and e.value.extra["existing_document_id"] == BUILTIN_ID


def test_builtin_kfs_is_listed_first_and_protected(lib):
    first = lib.list()[0]
    assert first["document_id"] == BUILTIN_ID and first["builtin"] and first["sha256"] == config.EXPECTED_SHA256 and first["page_count"] == 6
    assert (first["deletable"], first["reprocessable"]) == (False, False) and first["verification_status"] == "UNVERIFIED"


# ------------------------------------------------------------------ upload validation
@pytest.mark.parametrize("data,code,status", [
    (b"", "empty_file", 400), (b"hello, I am not a pdf", "not_a_pdf", 415), (b"%PDF-1.4 this is garbage", "unreadable_pdf", 422)])
def test_bad_uploads_are_rejected_with_a_clear_code_and_store_nothing(lib, data, code, status):
    with pytest.raises(LibraryError) as e:
        lib.upload(data, "x.pdf")
    assert (e.value.code, e.value.status) == (code, status)
    assert not any((lib.root / "originals").iterdir()) and lib.registry.all() == []


def test_oversize_encrypted_and_bad_type_are_rejected(lib, monkeypatch):
    with pytest.raises(LibraryError) as e:
        lib.upload(encrypted_pdf(), "locked.pdf")
    assert e.value.code == "encrypted_pdf"
    monkeypatch.setattr(libcore, "MAX_UPLOAD_BYTES", 100)
    with pytest.raises(LibraryError) as e:
        lib.upload(FEES_PDF, "big.pdf")
    assert (e.value.code, e.value.status) == ("file_too_large", 413)
    monkeypatch.undo()
    with pytest.raises(LibraryError) as e:
        lib.upload(FEES_PDF, "x.pdf", doc_type="not-a-type")
    assert e.value.code == "bad_doc_type"


# ------------------------------------------------------------------ storage: originals apart from extracted text and embeddings
def test_original_is_stored_read_only_and_apart_from_derived_data(lib):
    d = up(lib)
    orig = lib.root / d["original_file"]
    assert orig.read_bytes() == FEES_PDF and orig.parent.parent.name == "originals"
    assert not os.access(orig, os.W_OK) or not (orig.stat().st_mode & stat.S_IWRITE)
    ext, emb_dir = lib.root / "extracted" / d["document_id"], lib.root / "embeddings" / d["document_id"]
    assert {p.name for p in ext.iterdir()} == {"pages.json", "text.txt", "chunks.jsonl", "parents.json"} and {p.name for p in emb_dir.iterdir()} == {"vectors.npy", "meta.json"}
    assert not list(orig.parent.glob("*.json")) and len(list(orig.parent.iterdir())) == 1       # only the PDF sits with the original


# ------------------------------------------------------------------ extraction keeps pages and tables
def test_pages_and_text_keep_page_numbers_and_table_structure(lib):
    d = up(lib)
    pages = lib.pages(d["document_id"])["pages"]
    assert [p["page"] for p in pages] == [1, 2] and "Gold Savings Account Terms" in pages[0]["text"]
    rows = pages[1]["tables"][0]["rows"]
    assert rows == [["Fee", "Amount"], ["Late fee", "AED 50"], ["Card replacement", "AED 75"]] and pages[1]["tables"][0]["table_id"] == "p2-t1"
    assert lib.pages(d["document_id"], page=2)["pages"][0]["page"] == 2
    with pytest.raises(LibraryError) as e:
        lib.pages(d["document_id"], page=3)
    assert e.value.status == 404
    t = lib.text(d["document_id"])["text"]
    assert "--- page 1 ---" in t and "--- page 2 ---" in t and t.index("page 1 ---") < t.index("Late fee")


def test_table_rows_become_chunks_with_their_headers_and_page(lib):
    d = up(lib)
    ext = lib.root / "extracted" / d["document_id"]
    chunks = [json.loads(x) for x in (ext / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    parents = json.loads((ext / "parents.json").read_text(encoding="utf-8"))
    rows = [p for p in parents.values() if p["kind"] == "table_row"]
    # retrieval v2 (chunker generic-2): the PARENT is the whole row with its column headers, the CHILD is one cell with its row label and column
    assert {p["text"] for p in rows} == {"Late fee: Amount: AED 50", "Card replacement: Amount: AED 75"} and all(p["page"] == 2 for p in rows)
    cells = [c for c in chunks if c["kind"] == "table_cell"]
    assert any("Amount: AED 50" in c["text"] and c["row_label"] == "Late fee" and c["column"] == "Amount" for c in cells) and all(c["parent_id"] in parents for c in chunks)
    assert all(c["document_id"] == d["document_id"] for c in chunks) and any(c["kind"] == "text" and c["page"] == 1 for c in chunks)


def test_scanned_pages_are_reported_not_silently_skipped(lib, monkeypatch):
    monkeypatch.setenv("FAB_OCR", "off")                                   # this test is about reporting; OCR itself is tested in test_ingest_and_openai.py
    from fab.ingest import ocr
    monkeypatch.setattr(ocr, "_engine", None)
    mixed = up(lib, make_pdf([{"lines": ["Real text on page one of this document."]}, {"lines": []}]), version="2")
    assert mixed["extraction_status"] == "COMPLETED_WITH_WARNINGS" and any("page 2" in w and "OCR" in w for w in mixed["warnings"]) and mixed["searchable"]
    blank = up(lib, make_pdf([{"lines": []}, {"lines": []}]), version="3")
    assert blank["extraction_status"] == "FAILED" and not blank["searchable"] and "no readable text" in blank["errors"][0]["message"]


# ------------------------------------------------------------------ progress, errors, reprocessing, staleness
def test_progress_is_visible_while_processing_and_busy_documents_are_protected(lib, emb):
    emb.gate = threading.Event()
    rec = lib.upload(FEES_PDF, "slow.pdf", version="1")
    assert emb.started.wait(10)
    st = lib.status(rec["document_id"])
    assert st["embedding_status"] == "PROCESSING" and st["progress"]["stage"] == "embedding" and st["searchable"] is False
    for call in (lambda: lib.delete(rec["document_id"], rec["document_id"]), lambda: lib.reprocess(rec["document_id"]), lambda: lib.chunks_and_vectors(rec["document_id"])):
        with pytest.raises(LibraryError) as e:
            call()
        assert e.value.status == 409 and e.value.code == "still_processing"
    emb.gate.set()
    d = lib.wait(rec["document_id"])
    assert d["searchable"] and d["progress"]["stage"] == "done"


def test_extraction_failure_is_reported_and_reprocess_recovers(lib, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("table engine exploded")
    monkeypatch.setattr(libcore, "extract_any", boom)
    d = up(lib)
    assert d["extraction_status"] == "FAILED" and d["errors"][0]["stage"] == "extracting" and "table engine exploded" in d["errors"][0]["message"] and not d["searchable"]
    assert (lib.root / d["original_file"]).read_bytes() == FEES_PDF                        # the original is untouched by the failure
    with pytest.raises(LibraryError) as e:
        lib.pages(d["document_id"])
    assert e.value.code == "not_extracted"
    monkeypatch.undo()
    lib.reprocess(d["document_id"])
    d2 = lib.wait(d["document_id"])
    assert d2["extraction_status"] == "COMPLETED" and d2["errors"] == [] and d2["searchable"]


def test_embedding_failure_is_reported(lib, emb):
    emb.fail = "out of memory"
    d = up(lib)
    assert d["embedding_status"] == "FAILED" and d["extraction_status"] == "COMPLETED" and d["errors"][0]["stage"] == "embedding" and not d["searchable"]
    emb.fail = None
    lib.reprocess(d["document_id"])
    assert lib.wait(d["document_id"])["searchable"]


def test_configuration_change_marks_documents_stale_and_reprocess_clears_it(lib, emb):
    d = up(lib)
    assert d["stale"] is False
    emb.version = "v2"                                                                       # e.g. a new chunker, extractor or embedding model revision
    assert lib.get(d["document_id"])["stale"] is True and lib.list()[1]["stale"] is True
    before = lib.get(d["document_id"])["updated_at"]
    time.sleep(1.1)
    lib.reprocess(d["document_id"])
    d2 = lib.wait(d["document_id"])
    assert d2["stale"] is False and d2["processing_config"]["chunker"] == "v2" and d2["updated_at"] > before and d2["sha256"] == d["sha256"]


def test_a_tampered_original_is_not_processed(lib):
    d = up(lib)
    orig = lib.root / d["original_file"]
    os.chmod(orig, stat.S_IWRITE | stat.S_IREAD)
    orig.write_bytes(FEES_PDF + b"\n%tampered")
    lib.reprocess(d["document_id"])
    d2 = lib.wait(d["document_id"])
    assert d2["extraction_status"] == "FAILED" and "SHA-256" in d2["errors"][0]["message"]


def test_builtin_cannot_be_reprocessed_through_the_library(lib):
    with pytest.raises(LibraryError) as e:
        lib.reprocess(BUILTIN_ID)
    assert e.value.code == "builtin_not_reprocessable"


def test_documents_left_processing_by_a_crash_are_marked_failed_on_restart(tmp_path, emb):
    lib1 = DocumentLibrary(root=tmp_path / "library", embedder=emb)
    d = up(lib1)
    lib1.registry.update(d["document_id"], extraction_status="PROCESSING", embedding_status="PROCESSING")
    lib2 = DocumentLibrary(root=tmp_path / "library", embedder=emb)
    r = lib2.get(d["document_id"])
    assert r["extraction_status"] == "FAILED" and "stopped while this document was being processed" in r["errors"][-1]["message"]


# ------------------------------------------------------------------ versions
def test_versions_of_one_document_stay_identifiable(lib):
    v1 = up(lib, make_pdf([{"lines": ["Account terms. The monthly fee is AED 20."]}]), version="1.0", family="gold-terms", filename="terms-v1.pdf")
    v2 = up(lib, make_pdf([{"lines": ["Account terms. The monthly fee is AED 25."]}]), version="2.0", family="gold-terms", filename="terms-v2.pdf")
    assert v1["document_id"] != v2["document_id"] and v1["family"] == v2["family"] == "gold-terms"
    fam = lib.list(family="gold-terms")
    assert [d["version"] for d in fam] == ["1.0", "2.0"] and v1["document_id"].startswith("gold-terms-1-0-") and v2["document_id"].startswith("gold-terms-2-0-")
    clash = up(lib, make_pdf([{"lines": ["Another file claiming to be version 2.0 of the terms."]}]), version="2.0", family="gold-terms", filename="terms-other.pdf")
    assert any("already has the version label '2.0'" in w for w in clash["warnings"])


# ------------------------------------------------------------------ safe deletion
def test_delete_needs_confirmation_and_moves_files_to_trash(lib):
    d = up(lib)
    i = d["document_id"]
    for bad in (None, "wrong-id"):
        with pytest.raises(LibraryError) as e:
            lib.delete(i, bad)
        assert e.value.code == "confirmation_required" and lib.get(i)
    out = lib.delete(i, i)
    assert out["deleted"] and "trash" in out["moved_to"]
    trash = lib.root / out["moved_to"]
    assert (trash / "originals" / i / f"{d['sha256']}.pdf").read_bytes() == FEES_PDF and (trash / "registry_entry.json").exists()
    with pytest.raises(LibraryError) as e:
        lib.get(i)
    assert e.value.status == 404 and all(x["document_id"] != i for x in lib.list())
    assert up(lib)["document_id"] == i                                                         # the same bytes can be uploaded again after deletion


def test_builtin_and_unsafe_ids_cannot_be_deleted_or_used_as_paths(lib):
    with pytest.raises(LibraryError) as e:
        lib.delete(BUILTIN_ID, BUILTIN_ID)
    assert e.value.status == 403
    for bad in ("../etc", "a/b", "..", "UPPER", ""):
        with pytest.raises(LibraryError):
            lib.get(bad)


def test_registry_survives_a_restart(tmp_path, emb):
    d = up(DocumentLibrary(root=tmp_path / "library", embedder=emb))
    again = DocumentLibrary(root=tmp_path / "library", embedder=emb).get(d["document_id"])
    assert again["sha256"] == d["sha256"] and again["searchable"]
