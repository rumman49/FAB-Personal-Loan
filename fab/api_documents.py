"""Document management endpoints (all under /api/documents). Thin: every rule lives in fab/library/core.py.

  GET    /api/documents                          list (built-in KFS first); ?family=...  ?status=FAILED|COMPLETED|...
  POST   /api/documents/upload                   multipart: file (PDF) + doc_type, version, date, name, family   -> 202 and the record; processing runs in the background
  GET    /api/documents/{id}                     the full record (hash, versions, statuses, progress, errors, warnings, stale)
  GET    /api/documents/{id}/status              just the processing status, progress and errors (cheap to poll)
  GET    /api/documents/{id}/pages               pages with text and tables (rows of cells); ?page=3 for one page
  GET    /api/documents/{id}/text                the whole text with "--- page N ---" markers
  POST   /api/documents/{id}/reprocess           extract and embed again from the stored original (needed when the configuration changed: see `stale`)
  DELETE /api/documents/{id}?confirm={id}        safe delete: needs the id repeated, refuses the KFS and documents still processing, MOVES files to trash

Errors are {"detail": {"error": "<code>", "message": "<plain words>"}}. Uploaded documents are never verified, reviewed or licence-approved by any endpoint.
"""
from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import JSONResponse

from .library import DocumentLibrary
from .library.core import MAX_UPLOAD_BYTES


def build_router(get_library: Callable[[], DocumentLibrary]) -> APIRouter:
    r = APIRouter(prefix="/api/documents", tags=["documents"])

    @r.get("")
    def list_documents(family: str | None = Query(None), status: str | None = Query(None)) -> dict:
        docs = get_library().list(family=family, status=status)
        return dict(documents=docs, count=len(docs))

    @r.post("/upload", status_code=202)
    def upload(file: UploadFile = File(...), doc_type: str = Form("other"), version: str = Form(""), date: str = Form(""),
              name: str = Form(""), family: str = Form(""), effective_date: str = Form("")) -> JSONResponse:
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        rec = get_library().upload(data, file.filename or "document.pdf", doc_type=doc_type, version=version, date=date, name=name, family=family, effective_date=effective_date)
        return JSONResponse(rec, status_code=202, headers={"Location": f"/api/documents/{rec['document_id']}"})

    @r.get("/{document_id}")
    def get_document(document_id: str) -> dict:
        return get_library().get(document_id)

    @r.get("/{document_id}/status")
    def get_status(document_id: str) -> dict:
        return get_library().status(document_id)

    @r.get("/{document_id}/pages")
    def get_pages(document_id: str, page: int | None = Query(None, ge=1)) -> dict:
        return get_library().pages(document_id, page)

    @r.get("/{document_id}/text")
    def get_text(document_id: str) -> dict:
        return get_library().text(document_id)

    @r.post("/{document_id}/reprocess", status_code=202)
    def reprocess(document_id: str) -> JSONResponse:
        return JSONResponse(get_library().reprocess(document_id), status_code=202)

    @r.delete("/{document_id}")
    def delete(document_id: str, confirm: str | None = Query(None, description="Repeat the document id to confirm")) -> dict:
        return get_library().delete(document_id, confirm)

    return r
