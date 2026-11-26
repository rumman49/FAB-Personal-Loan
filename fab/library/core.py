"""The document library: upload, ingestion jobs, status, pages and text, reprocessing, safe deletion.

Rules enforced here:
  * an upload is checked (is it a PDF, size, pages, password) and hashed; the same bytes can never be stored twice
  * the original is stored once, read-only, apart from everything derived from it
  * extraction and embedding run in ONE background worker (embedding is CPU heavy); progress and errors are visible while it runs
  * nothing uploaded is ever verified, reviewed or licence-approved: those fields are fixed constants set at upload
  * deleting needs the document id repeated as confirmation, refuses the built-in KFS and anything still processing, and MOVES the files to trash
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import threading
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .. import config
from .embedder import E5Embedder
from ..ingest import IngestError, detect_format, extract_any
from ..ingest.chunker import build_chunks as build_chunks_v2
from .extract import open_pdf
from .registry import BUILTIN_ID, ID_RE, LibraryError, Registry, builtin_record, make_document_id, now, slug

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DOC_TYPES = ("key_facts_statement", "policy", "terms_and_conditions", "product_guide", "regulation", "report", "other")
EDITABLE_TEXT_LIMIT = 200
DATE_RE = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")


class DocumentLibrary:
    def __init__(self, root: Path | None = None, embedder=None):
        self.root = Path(root or os.environ.get("FAB_LIBRARY_DIR") or (config.DATA_DIR / "library"))
        for sub in ("originals", "extracted", "embeddings", "trash"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self.registry = Registry(self.root)
        self.embedder = embedder or E5Embedder()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingest")
        self._futures: dict[str, Future] = {}
        self._cache: dict[str, tuple] = {}
        self._cache_lock = threading.Lock()
        self._recover_interrupted()

    # ------------------------------------------------------------------ helpers
    def _dir(self, kind: str, document_id: str) -> Path:
        if not ID_RE.match(document_id):                                 # never build a path from an unchecked id
            raise LibraryError("bad_id", "That is not a valid document id.", 400)
        return self.root / kind / document_id

    def _recover_interrupted(self) -> None:
        for d in self.registry.all():
            if d["extraction_status"] in ("QUEUED", "PROCESSING") or d["embedding_status"] == "PROCESSING":
                self.registry.mutate(d["document_id"], lambda r: r.update(
                    extraction_status="FAILED", embedding_status="FAILED", progress=dict(stage="interrupted", done=0, total=0),
                    errors=r["errors"] + [dict(stage="startup", message="The server stopped while this document was being processed. Use reprocess.", at=now())]))

    @staticmethod
    def _busy(d: dict) -> bool:
        """True while a worker may still be writing this document (extraction queued/running OR embedding running)."""
        return d["extraction_status"] in ("QUEUED", "PROCESSING") or d["embedding_status"] == "PROCESSING"

    def _view(self, d: dict) -> dict:
        d = dict(d)
        cfg_hash = self.embedder.config_hash()
        built = (d.get("processing_config") or {}).get("hash")
        d["stale"] = bool(not d.get("builtin") and d["embedding_status"] == "COMPLETED" and built != cfg_hash)
        d["searchable"] = bool(d["embedding_status"] == "COMPLETED" and d["extraction_status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"))
        d["deletable"] = not d.get("builtin") and not self._busy(d)
        d["reprocessable"] = not d.get("builtin") and not self._busy(d)
        return d

    # ------------------------------------------------------------------ read
    def list(self, family: str | None = None, status: str | None = None) -> list[dict]:
        docs = [builtin_record()] + sorted(self.registry.all(), key=lambda d: d["uploaded_at"] or "")
        docs = [self._view(d) for d in docs]
        if family:
            docs = [d for d in docs if d["family"] == family]
        if status:
            docs = [d for d in docs if d["extraction_status"] == status or d["embedding_status"] == status]
        return docs

    def get(self, document_id: str) -> dict:
        if document_id == BUILTIN_ID:
            return self._view(builtin_record())
        d = self.registry.get(document_id) if ID_RE.match(document_id) else None
        if not d:
            raise LibraryError("not_found", "No document with that id.", 404)
        return self._view(d)

    def status(self, document_id: str) -> dict:
        d = self.get(document_id)
        keys = ("document_id", "extraction_status", "embedding_status", "progress", "errors", "warnings", "stale", "searchable", "chunk_count", "updated_at")
        return {k: d.get(k) for k in keys}

    def pages(self, document_id: str, page: int | None = None) -> dict:
        d = self.get(document_id)
        if d.get("builtin"):
            pages = [json.loads(ln) for ln in open(config.DATA_DIR / "extraction" / "pages.jsonl", encoding="utf-8")]
            tbl = json.loads((config.DATA_DIR / "extraction" / "tables.json").read_text(encoding="utf-8"))["rows"]
            out = [dict(page=p["page"], text=p["text"], tables=[r for r in tbl if r["page"] == p["page"]]) for p in pages]
        else:
            self._require_extracted(d)
            raw = json.loads((self._dir("extracted", document_id) / "pages.json").read_text(encoding="utf-8"))
            out = [dict(page=p["page"], text=p["text"], tables=p["tables"]) for p in raw]
        if page is not None:
            out = [p for p in out if p["page"] == page]
            if not out:
                raise LibraryError("page_not_found", f"The document has no page {page}.", 404)
        return dict(document_id=document_id, page_count=d["page_count"], version=d["version"], pages=out)

    def text(self, document_id: str) -> dict:
        d = self.pages(document_id)
        body = "".join(f"\n\n--- page {p['page']} ---\n\n{p['text'].strip()}" for p in d["pages"]).strip()
        return dict(document_id=document_id, page_count=d["page_count"], version=d["version"], text=body)

    def _require_extracted(self, d: dict) -> None:
        if d["extraction_status"] in ("QUEUED", "PROCESSING"):
            raise LibraryError("still_processing", "The document is still being processed.", 409)
        if d["extraction_status"] == "FAILED" or not (self._dir("extracted", d["document_id"]) / "pages.json").exists():
            raise LibraryError("not_extracted", "The document has no extracted text (extraction failed). See its status for the error.", 409)

    # ------------------------------------------------------------------ upload
    def upload(self, data: bytes, filename: str, *, doc_type: str = "other", version: str = "", date: str = "", name: str = "", family: str = "", effective_date: str = "") -> dict:
        if not data:
            raise LibraryError("empty_file", "The uploaded file is empty.", 400)
        if len(data) > MAX_UPLOAD_BYTES:
            raise LibraryError("file_too_large", f"The file is {len(data) / 1e6:.1f} MB; the limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", 413)
        try:
            fmt = detect_format(filename or "document.pdf", data)         # pdf, docx, txt, md, html, xlsx or csv; a renamed file is rejected
        except IngestError as e:
            raise LibraryError(e.code, e.message, e.status) from None
        if doc_type not in DOC_TYPES:
            raise LibraryError("bad_doc_type", f"doc_type must be one of: {', '.join(DOC_TYPES)}.", 422)
        if effective_date and not DATE_RE.fullmatch(effective_date.strip()):
            raise LibraryError("bad_effective_date", "effective_date must look like 2026, 2026-11 or 2026-11-30.", 422)
        for label, val in (("version", version), ("date", date), ("name", name), ("family", family)):
            if len(val) > EDITABLE_TEXT_LIMIT:
                raise LibraryError("field_too_long", f"{label} is too long (limit {EDITABLE_TEXT_LIMIT} characters).", 422)
        import hashlib
        sha = hashlib.sha256(data).hexdigest()
        if sha == config.EXPECTED_SHA256:
            raise LibraryError("duplicate_document", "This is the built-in FAB KFS; it is already in the library.", 409, existing_document_id=BUILTIN_ID)
        # Check the PDF can really be opened (password, corrupt, page limit) from memory, BEFORE anything is written to disk.
        if fmt == "pdf":
            doc = open_pdf(data=data)
            pages = doc.page_count
            doc.close()
        else:                                                              # other formats: read once to validate them and count their sections
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                tp = Path(td) / ("upload" + Path(filename or "x").suffix.lower())
                tp.write_bytes(data)
                try:
                    pages = len(extract_any(tp, fmt, ocr=False)["pages"])
                except IngestError as e:
                    raise LibraryError(e.code, e.message, e.status) from None
        stem = Path(filename or "document.pdf").name.rsplit(".", 1)[0]
        fam = slug(family or stem, 30)
        ver = version.strip() or "unspecified"
        warnings = []
        with self.registry.lock:
            dup = self.registry.find_hash(sha)
            if dup:
                raise LibraryError("duplicate_document", f"This exact file is already in the library as '{dup['document_id']}'.", 409, existing_document_id=dup["document_id"])
            same = [d for d in self.registry.all() if d["family"] == fam and d["version"] == ver]
            if same:
                warnings.append(f"Another document in family '{fam}' already has the version label '{ver}' ({same[0]['document_id']}) but different content. Check the version label.")
            doc_id = make_document_id(fam, ver, sha)
            odir = self._dir("originals", doc_id)
            odir.mkdir(parents=True, exist_ok=True)
            ext = Path(filename or "x").suffix.lower() or ".pdf"
            opath = odir / f"{sha}{ext}"
            opath.write_bytes(data)
            os.chmod(opath, stat.S_IREAD)                                    # read-only: nothing downstream may change an original
            rec = dict(document_id=doc_id, name=Path(filename or "document.pdf").name[:200], display_name=(name.strip() or stem)[:EDITABLE_TEXT_LIMIT],
                       doc_type=doc_type, family=fam, version=ver, date=date.strip(), page_count=pages, size_bytes=len(data), sha256=sha,
                       licence_status="PENDING", extraction_status="QUEUED", embedding_status="PENDING", review_status="PENDING",
                       verification_status="UNVERIFIED", builtin=False, uploaded_at=now(), updated_at=now(), chunk_count=None,
                       progress=dict(stage="queued", done=0, total=pages), errors=[], warnings=warnings, processing_config=None, scope="documents",
                       original_file=f"originals/{doc_id}/{sha}{ext}", source_format=fmt,
                       effective_date=effective_date.strip() or (date.strip() if DATE_RE.fullmatch(date.strip()) else ""), extraction_method=None, ocr_used=False)
            self.registry.add(rec)
        self.submit(doc_id)
        return self.get(doc_id)

    # ------------------------------------------------------------------ jobs
    def submit(self, document_id: str) -> Future:
        fut = self._pool.submit(self._process, document_id)
        self._futures[document_id] = fut
        return fut

    def wait(self, document_id: str, timeout: float = 120) -> dict:
        fut = self._futures.get(document_id)
        if fut:
            fut.result(timeout=timeout)
        return self.get(document_id)

    def _progress(self, document_id: str, stage: str, done: int, total: int) -> None:
        self.registry.mutate(document_id, lambda r: r.update(progress=dict(stage=stage, done=done, total=total)))

    def _fail(self, document_id: str, stage: str, message: str, which: str) -> None:
        def f(r):
            r["errors"] = r["errors"] + [dict(stage=stage, message=message[:500], at=now())]
            r["progress"] = dict(stage="failed", done=r["progress"].get("done", 0), total=r["progress"].get("total", 0))
            if which == "extraction":
                r["extraction_status"] = "FAILED"
            r["embedding_status"] = "FAILED"
        self.registry.mutate(document_id, f)

    def _process(self, document_id: str) -> None:
        d = self.registry.get(document_id)
        if not d:
            return
        original = self.root / d["original_file"]
        self.registry.mutate(document_id, lambda r: r.update(extraction_status="PROCESSING", embedding_status="PENDING", errors=[], progress=dict(stage="extracting", done=0, total=d["page_count"])))
        try:
            from .core_hash import sha256_file
            if sha256_file(original) != d["sha256"]:
                raise LibraryError("original_changed", "The stored original no longer matches its recorded SHA-256. It was NOT processed.", 409)
            result = extract_any(original, d.get("source_format") or "pdf", lambda i, n: self._progress(document_id, "extracting", i, n))
        except (LibraryError, IngestError) as e:
            return self._fail(document_id, "extracting", e.message, "extraction")
        except Exception as e:  # noqa: BLE001
            return self._fail(document_id, "extracting", f"{type(e).__name__}: {e}", "extraction")
        try:
            self._progress(document_id, "chunking", 0, 0)
            chunks, parents = build_chunks_v2(dict(document_id=document_id, version=d["version"], family=d["family"], effective_date=d.get("effective_date"), title=d["display_name"]), result)
            if not chunks:
                raise LibraryError("no_chunks", "No searchable text was found in the document.", 422)
            edir = self._dir("extracted", document_id)
            tmp = edir.with_name(edir.name + ".tmp")
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            (tmp / "pages.json").write_text(json.dumps(result["pages"], ensure_ascii=False), encoding="utf-8", newline="\n")
            (tmp / "text.txt").write_text("\n\n".join(p["text"] for p in result["pages"]), encoding="utf-8", newline="\n")
            (tmp / "parents.json").write_text(json.dumps(parents, ensure_ascii=False), encoding="utf-8", newline="\n")
            (tmp / "chunks.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in chunks) + "\n", encoding="utf-8", newline="\n")
            shutil.rmtree(edir, ignore_errors=True)
            os.replace(tmp, edir)
            ext_status = "COMPLETED_WITH_WARNINGS" if result["warnings"] else "COMPLETED"
            self.registry.mutate(document_id, lambda r: r.update(extraction_status=ext_status, extraction_method=result["method"], ocr_used=bool(result["ocr_pages"]), page_count=len(result["pages"]), warnings=[w for w in r["warnings"] if w.startswith("Another document")] + result["warnings"],
                                                                 chunk_count=len(chunks), embedding_status="PROCESSING", progress=dict(stage="embedding", done=0, total=len(chunks))))
        except (LibraryError, IngestError) as e:
            return self._fail(document_id, "chunking", e.message, "extraction")
        except Exception as e:  # noqa: BLE001
            return self._fail(document_id, "chunking", f"{type(e).__name__}: {e}", "extraction")
        try:
            vecs = self.embedder.encode_passages([c["text"] for c in chunks], lambda i, n: self._progress(document_id, "embedding", i, n))
            # A document is only "indexed" if there is exactly one finite vector per chunk. Anything else would fail (or silently mis-rank) at search time.
            if len(vecs) != len(chunks) or vecs.ndim != 2:
                raise RuntimeError(f"the embedder returned {len(vecs)} vectors for {len(chunks)} chunks")
            if not np.isfinite(vecs).all():
                raise RuntimeError("the embedder returned vectors containing NaN or infinity")
            vdir = self._dir("embeddings", document_id)
            vdir.mkdir(parents=True, exist_ok=True)
            cfg = self.embedder.config() | dict(hash=self.embedder.config_hash())
            np.save(vdir / "vectors.npy", vecs)
            (vdir / "meta.json").write_text(json.dumps(dict(config=cfg, chunks=len(chunks), created=now()), indent=1), encoding="utf-8", newline="\n")
            with self._cache_lock:
                self._cache.pop(document_id, None)
            self.registry.mutate(document_id, lambda r: r.update(embedding_status="COMPLETED", processing_config=cfg, progress=dict(stage="done", done=len(chunks), total=len(chunks))))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._fail(document_id, "embedding", f"{type(e).__name__}: {e}", "embedding")

    # ------------------------------------------------------------------ reprocess / delete
    def reprocess(self, document_id: str) -> dict:
        d = self.get(document_id)
        if d.get("builtin"):
            raise LibraryError("builtin_not_reprocessable", "The built-in KFS is rebuilt with its own pipeline (python -m fab.extract, fab.facts), not through this API.", 409)
        if self._busy(d):
            raise LibraryError("still_processing", "The document is already being processed.", 409)
        self.registry.mutate(document_id, lambda r: r.update(extraction_status="QUEUED", embedding_status="PENDING", progress=dict(stage="queued", done=0, total=r["page_count"])))
        self.submit(document_id)
        return self.get(document_id)

    def delete(self, document_id: str, confirm: str | None) -> dict:
        d = self.get(document_id)
        if d.get("builtin"):
            raise LibraryError("builtin_not_deletable", "The built-in FAB KFS cannot be deleted.", 403)
        if confirm != document_id:
            raise LibraryError("confirmation_required", f"To delete, repeat the document id as confirmation: DELETE /api/documents/{document_id}?confirm={document_id}", 400)
        if self._busy(d):
            raise LibraryError("still_processing", "The document is being processed; wait until it finishes, then delete it.", 409)
        trash = self.root / "trash" / f"{document_id}-{now().replace(':', '').replace('-', '')}"
        trash.mkdir(parents=True)
        for kind in ("originals", "extracted", "embeddings"):
            src = self._dir(kind, document_id)
            if src.exists():
                for p in src.rglob("*"):
                    if p.is_file():
                        os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
                (trash / kind).mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(trash / kind / document_id))
        (trash / "registry_entry.json").write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        self.registry.remove(document_id)
        with self._cache_lock:
            self._cache.pop(document_id, None)
        return dict(document_id=document_id, deleted=True, moved_to=str(trash.relative_to(self.root)), note="Files were moved to the library's trash folder, not erased.")

    # ------------------------------------------------------------------ data for retrieval
    def chunks_and_vectors(self, document_id: str):
        d = self.get(document_id)
        if d.get("builtin"):
            raise LibraryError("builtin_uses_kfs_retriever", "The built-in KFS is searched by the KFS retriever.", 400)
        if self._busy(d):
            raise LibraryError("still_processing", f"'{document_id}' is still being processed.", 409)
        if not d["searchable"]:
            raise LibraryError("not_searchable", f"'{document_id}' cannot be searched (extraction or embedding failed). See its status.", 409)
        vpath = self._dir("embeddings", document_id) / "vectors.npy"
        with self._cache_lock:
            hit = self._cache.get(document_id)
            if hit and hit[0] == vpath.stat().st_mtime:
                return hit[1], hit[2], d
            chunks = [json.loads(ln) for ln in open(self._dir("extracted", document_id) / "chunks.jsonl", encoding="utf-8") if ln.strip()]
            vecs = np.load(vpath)
            self._cache[document_id] = (vpath.stat().st_mtime, chunks, vecs)
            return chunks, vecs, d

    def index_parts(self, document_id: str):
        """(children, parents, vectors, record) for retrieval v2. Documents processed before chunker generic-2 have no parents.json: each old chunk then
        stands for its own parent, so they keep working (and are reported STALE until reprocessed)."""
        children, vecs, d = self.chunks_and_vectors(document_id)
        ppath = self._dir("extracted", document_id) / "parents.json"
        if ppath.exists():
            parents = json.loads(ppath.read_text(encoding="utf-8"))
        else:
            parents = {c["chunk_id"]: dict(parent_id=c["chunk_id"], text=c["text"], page=c["page"], locator=f"page {c['page']}", section="", row_label="", kind=c.get("kind", "text"),
                                            ocr=False, products=[], document_id=document_id, version=d["version"], family=d["family"], effective_date=d.get("effective_date"),
                                            document_title=d["display_name"]) for c in children}
            children = [dict(c, parent_id=c["chunk_id"], version=d["version"], family=d["family"], effective_date=d.get("effective_date"), locator=f"page {c['page']}", section="") for c in children]
        return children, parents, vecs, d

    def contacts(self, document_id: str) -> set[str]:
        from ..guardrails import kfs_contacts
        return kfs_contacts(self.text(document_id)["text"])
