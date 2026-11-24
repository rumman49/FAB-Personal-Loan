# API contract used by the frontend

**Source of truth: the backend** (`fab/api.py`, `fab/api_documents.py`). The frontend never edits them. `src/api/http.ts` is the only file
that knows backend field names; it maps them into the view models in `src/api/types.ts`.

Status (2026-11-25):
- **Built and used live:** `GET /api/health`, `POST /api/chat`, and all `/api/documents*` endpoints below.
- **Not built (frontend falls back to the labelled snapshot):** `GET /api/facts`, `GET /api/evaluation`, `GET /api/settings`.
  These are still PROPOSED by the frontend; shapes are in `types.ts`.

Errors: `{"detail": {"error": "<code>", "message": "<plain words>"}}` (e.g. `duplicate_document` 409, `not_a_pdf` 415, `file_too_large` 413,
`confirmation_required` 400, `still_processing` 409, `not_found` 404). The frontend shows `message` as is. Only a plain `{"detail": "Not Found"}`
404 (no `error` code) means "endpoint missing" and triggers the snapshot fallback.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | Backend, LLM and index status |
| POST | `/api/chat` | `{question}`; the backend also accepts `document_ids` (not used by the UI yet) |
| GET | `/api/documents` | `{documents: Record[], count}`; built-in KFS first |
| POST | `/api/documents/upload` | multipart: `file`, `doc_type`, `version`, `date`, `name`, `family`. Returns 202 and the record; processing continues in the background |
| GET | `/api/documents/{id}` | one record |
| GET | `/api/documents/{id}/pages` | `{pages: [{page, text, tables}]}`. 409 while processing or after a failed extraction |
| POST | `/api/documents/{id}/reprocess` | 202 and the record |
| DELETE | `/api/documents/{id}?confirm={id}` | the id must be repeated; refuses the KFS and busy documents; files go to a trash folder |
| GET | `/api/documents/{id}/status`, `/text` | exist in the backend; not used by the UI |
| PROPOSED | `/api/facts`, `/api/evaluation`, `/api/settings` | not built yet |

How the UI uses the document record:
- Name = `display_name`; type label from `doc_type`; `version: "unspecified"` and an empty `date` are shown as "Not provided".
- Ingestion state is derived from `extraction_status` / `embedding_status` / `progress` / `errors` (`ingestionOf` in `http.ts`). Extraction counts as
  the first 50% of the progress bar and embedding as the second 50%. "Ingested" never means reviewed or verified.
- `review_status` and `verification_status` are shown separately; green only for statuses starting with `VERIFIED` or `APPROVED`.
- `stale` shows "Out of date: reprocess". `deletable` / `reprocessable` disable the buttons. `warnings` are shown as notes.
- The Library polls `GET /api/documents` every 2 s while any document is queued or processing.

**Dependency for the backend session:** there is no endpoint that serves an original PDF. The Explorer therefore shows the PDF only for the
built-in KFS (a hash-verified copy in `public/snapshot`) and shows extracted text and tables for uploaded documents.
A `GET /api/documents/{id}/pdf` endpoint would let the Explorer show the original for every document.

Rules the frontend relies on:
- `ChatResponse.supported = false` means the assistant could not answer from the document. It must carry no invented answer.
- Every citation has `document_title`, `document_version`, `page`.
- Fact rows keep `extraction_status` and `review_status`. The frontend never shows a fact as verified unless `review_status === "VERIFIED"`.
- `/api/evaluation` returns only measured results. If nothing was run, return `stages: []`.

## Data modes
- **api**: Each section calls its endpoint. If one endpoint is missing (404/405/502/unreachable), that section
  falls back to the snapshot/mock and shows a "Snapshot" badge. Real errors (e.g. 409 duplicate, 500) are shown, never hidden.
- **snapshot**: backend unreachable. Static files in `public/snapshot/` are read. They are copies of real project files made by
  `npm run snapshot` (read-only export from `../data`). Chat in this mode is a keyword lookup over the fact table, labelled MOCK.
- **Temporary document mock** (`src/api/snapshot.ts`): the library shows the real FAB KFS plus files uploaded in the current browser tab
  (memory and blob URLs only, lost on reload; no permanent fake records). It really reads the file, checks it starts with `%PDF-`,
  computes SHA-256, estimates the page count (or "unknown"), and rejects duplicates. It does **not** extract text/tables or embed, so
  uploads show "NOT EXTRACTED (mock: no backend)". Reprocess is unavailable; the built-in FAB KFS cannot be deleted.
