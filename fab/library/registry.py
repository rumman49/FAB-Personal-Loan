"""The document registry: one JSON file, written atomically, guarded by a lock. Plain files; no database.

Storage layout (originals, extracted text and embeddings are kept apart, so a bad extraction can never touch an original):
  data/library/registry.json
  data/library/originals/<document_id>/<sha256>.pdf         the uploaded bytes, read-only, never rewritten
  data/library/extracted/<document_id>/{pages.json,text.txt,chunks.jsonl}
  data/library/embeddings/<document_id>/{vectors.npy,meta.json}
  data/library/trash/<document_id>-<time>/                  soft-deleted documents (recoverable by hand)

Status vocabulary (machine progress only; nothing here ever means "verified"):
  extraction_status  QUEUED | PROCESSING | COMPLETED | COMPLETED_WITH_WARNINGS | FAILED
  embedding_status   PENDING | PROCESSING | COMPLETED | FAILED
  verification_status  always UNVERIFIED  (no code path in this module or the API sets it to anything else)
  review_status        always PENDING     (a human sponsor decision, outside this system)
  licence_status       always PENDING     (a human decision; never set by software)
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
import threading
from pathlib import Path

from .. import config

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,90}$")
BUILTIN_ID = config.DOC_ID.lower()


class LibraryError(Exception):
    """An error the API can show to the user: a short machine code, a plain message and an HTTP status."""

    def __init__(self, code: str, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra


def slug(text: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "doc"


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def make_document_id(family: str, version: str, sha256: str) -> str:
    """Readable and unique: family + version + first 8 hash characters. Two versions of one document have different ids."""
    return f"{slug(family, 30)}-{slug(version, 20)}-{sha256[:8]}"


def builtin_record() -> dict:
    """The FAB KFS as a registry entry. It is built by the KFS-specific pipeline (fab.extract / fab.facts), lives outside the library folders,
    and cannot be deleted or reprocessed through the document API."""
    return dict(document_id=BUILTIN_ID, name="personal-loan-en.pdf", display_name=config.DOC_TITLE, doc_type="key_facts_statement",
                family="fab-personal-loan-kfs", version=config.DOC_VERSION, date="November 2026 (as printed; no day given)",
                page_count=config.EXPECTED_PAGES, size_bytes=config.EXPECTED_BYTES, sha256=config.EXPECTED_SHA256,
                licence_status="PENDING", extraction_status="COMPLETED", embedding_status="COMPLETED",
                review_status="PENDING", verification_status="UNVERIFIED", builtin=True,
                uploaded_at=None, updated_at=None, chunk_count=None, progress=dict(stage="done", done=1, total=1), errors=[],
                warnings=["Built-in document, prepared by the KFS-specific pipeline. Its 95 extracted figures are an UNVERIFIED draft."],
                processing_config=None, scope="kfs", source_format="pdf", effective_date="2026-11", extraction_method="pymupdf", ocr_used=False)


class Registry:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "registry.json"
        self.lock = threading.RLock()
        self._docs: dict[str, dict] = {}
        if self.path.exists():
            self._docs = json.loads(self.path.read_text(encoding="utf-8")).get("documents", {})

    def _save(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"documents": self._docs}, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, self.path)                                   # atomic: a crash never leaves half a registry

    def all(self) -> list[dict]:
        with self.lock:
            return [copy.deepcopy(d) for d in self._docs.values()]

    def get(self, document_id: str) -> dict | None:
        with self.lock:
            d = self._docs.get(document_id)
            return copy.deepcopy(d) if d else None

    def find_hash(self, sha256: str) -> dict | None:
        with self.lock:
            for d in self._docs.values():
                if d["sha256"] == sha256:
                    return copy.deepcopy(d)
        return None

    def add(self, rec: dict) -> None:
        with self.lock:
            if rec["document_id"] in self._docs:
                raise LibraryError("duplicate_id", "A document with this id already exists.", 409)
            self._docs[rec["document_id"]] = rec
            self._save()

    def update(self, document_id: str, **fields) -> dict:
        with self.lock:
            d = self._docs[document_id]
            d.update(fields)
            d["updated_at"] = now()
            self._save()
            return copy.deepcopy(d)

    def mutate(self, document_id: str, fn) -> dict:
        """Change nested fields under the lock (fn receives the live record)."""
        with self.lock:
            d = self._docs[document_id]
            fn(d)
            d["updated_at"] = now()
            self._save()
            return copy.deepcopy(d)

    def remove(self, document_id: str) -> dict:
        with self.lock:
            d = self._docs.pop(document_id)
            self._save()
            return d
