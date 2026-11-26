# FAB Personal Loan KFS Assistant

Answers customer questions about one document: the FAB conventional Personal Loan Key Facts Statement (KFS), November 2026, Version 18.
Every answer cites the document, version and page. It never decides loan approval, and it never invents a figure.

**Draft status:** the 95 figures in the fact table are AI-extracted and NOT independently verified. Every answer says so.
Use no real customer data: the question and the retrieved KFS text are sent to Groq for the answer.

## Set up (once)

```
uv venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
.venv/Scripts/python.exe -m fab.models          # downloads the e5 embedding model (about 1.2 GB), then everything runs from the local cache
```

Put your Groq key in a file named `.env` in this folder (it is ignored by git; never share it):

```
GROQ_API_KEY=your-key-here
```

Without a key the assistant still starts. Safety, refusal and "not covered" answers work; questions that need the model get a safe fallback.

## Use

```
.venv/Scripts/python.exe -m fab.cli models                       # which Groq model ids your key can use
.venv/Scripts/python.exe -m fab.cli health                       # what is configured, what is still unverified
.venv/Scripts/python.exe -m fab.cli ask "What is the early settlement fee?"
.venv/Scripts/python.exe -m fab.cli ask --json "What is the minimum salary?"
.venv/Scripts/python.exe -m fab.cli chat                         # keep asking
.venv/Scripts/python.exe -m fab.cli serve --port 8000            # API on http://127.0.0.1:8000  (docs at /docs)
```

API: `GET /health`, `POST /ask` with `{"question": "..."}`. The answer has: `answer`, `status`, `refusal_reason`, `citations`, `product`, `intent`,
`answer_kind`, `router`, `facts_status`, `notice`, `warnings`, `model`, `seconds`.

Documents: upload PDFs and ask questions about them (the KFS stays the default):

```
curl -F "file=@policy.pdf" -F "doc_type=policy" -F "version=2.0" -F "name=Credit Policy" http://127.0.0.1:8000/api/documents/upload
curl http://127.0.0.1:8000/api/documents                                   # statuses and progress
curl -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d '{"question":"...","document_ids":["<id>"]}'
curl -X DELETE "http://127.0.0.1:8000/api/documents/<id>?confirm=<id>"     # moves files to trash
```
Endpoints, rules and limits: `docs/PROGRESS.md`, section "Multi-document library". Uploaded documents are never marked verified or approved.

Settings (environment variables): `GROQ_API_KEY`, `FAB_GROQ_MODEL`, `FAB_ROUTER` (`tfidf` | `rules` | `none`), `FAB_REQUIRE_VERIFIED_FACTS=1`
(refuse to release answers while the fact table is unverified).

## Test

```
.venv/Scripts/python.exe -m pytest -q
FAB_LIVE_GROQ=1 .venv/Scripts/python.exe -m pytest tests/test_groq.py -k LIVE     # one real Groq call (needs the key)
```

Progress, decisions and open items: `docs/PROGRESS.md`. Project rules: `CLAUDE.md`.
