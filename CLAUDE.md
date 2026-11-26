# CLAUDE.md
# FAB Personal Loan AI Assistant

## Project overview

Build a local RAG-based question-answering assistant using the official FAB Conventional Personal Loan Key Facts Statement (KFS), Version 18, November 2026.

This is a single-document banking assistant, not a general banking chatbot or lending decision system.

Read the master project instructions before making significant changes.

## Communication

- Always explain things in simple English.
- Assume the project owner is learning.
- Explain technical terms before using them.
- Explain why a technology or approach is needed.
- Use examples and diagrams when useful.
- Do not overwhelm the owner with unnecessary technical jargon.

## Working method

Use the installed BMAD Method in a lightweight way.

Maintain only five major milestones:

1. Discovery and Setup.
2. PDF Data Engineering.
3. RAG Research and Approval.
4. AI Development.
5. Evaluation and Handover.

Do not create excessive epics, stories or documentation.

Create stories only when they provide real value. Plan only the next milestone.

Maintain one simple project progress tracker.

## Approval rules

The human owner makes final architecture decisions.

Never implement an unapproved:

- Retrieval strategy.
- Chunking strategy.
- Metadata schema.
- Fact-table schema.
- Embedding strategy.
- Router architecture.
- Major dependency.

Research alternatives, explain trade-offs, present numbered options and wait for explicit approval.

Never treat silence as approval.

## Banking accuracy

- Never invent fees, rates or eligibility conditions.
- Never mix the five FAB loan product categories.
- Preserve all numerical qualifiers and conditions.
- Never present a starting interest rate as guaranteed.
- Never make loan approval or rejection decisions.
- Never request OTPs or PINs.
- Do not invent bank contact details or security procedures.
- Use only supported document evidence and verified facts.
- Preserve disputed figures for sponsor review.

## Source integrity

- Never modify the original FAB PDF.
- Verify its SHA-256 against the manifest.
- Preserve document version and page citations.
- Keep extraction and review status separate.
- Never claim a human review or licence approval has occurred without evidence.

## Technical rules

- Python 3.12 is the initial environment candidate.
- Answer LLM: **Groq API** (owner decision 2026-11-25, final; it replaces the earlier local-Ollama plan). Local LLMs (Ollama, Qwen) are NOT used.
  What goes to Groq: only the customer's question, the retrieved KFS evidence text and the system rules, over HTTPS. Never send anything else
  (no logs, no fact table, no real customer data, no personal or project details). No question is ever sent without retrieved evidence.
- Groq key: environment variable `GROQ_API_KEY` or the git-ignored `.env` file only. Never print, log or commit it; if one is pasted into chat,
  do not store it and tell the owner to rotate it. The model id is documented in `fab/llm.py` (never invent one; check `python -m fab.cli models`).
- The embedding model for retrieval stays local (sentence-transformers, CPU PyTorch, pinned in `requirements.txt`); the current candidate is
  `intfloat/multilingual-e5-base`. The nomic-embed-text baseline was dropped.
- No model fine-tuning.
- Prefer simple, modular and testable Python.
- Avoid unnecessary databases and dependencies.
- Preserve reproducibility.
- Write tests for important functionality.

## Existing tool fixes

The first code milestone must address:

1. Windows path separator handling.
2. The old RISK_BANKING folder dependency.
3. The missing actual answer-generation length limit.

Do not rewrite working code unnecessarily.

## Development workflow

For every meaningful change:

1. Explain the change.
2. Explain why it is needed.
3. Identify affected files.
4. Implement only approved work.
5. Run relevant tests.
6. Report actual results.
7. Update the progress tracker.

Use these status labels:

- PROPOSED
- APPROVED
- PENDING
- PASS
- FAIL
- BLOCKED
- NOT TESTED

Never fabricate test results.

## Current project status

Tracker: `docs/PROGRESS.md` (the only tracker). Update it with every meaningful change.

Approved by the owner (2026-11-24):
- Overall benchmark direction, run in **stages** (A baselines, B chunking, C embedding/retrieval, D rerankers, E metadata filtering,
  F best combinations). Do not run the 90-configuration grid unless staged results justify it.
- Milestone 1 and Milestone 2 may proceed. All AI-made extractions and relevance labels are **UNVERIFIED**; second-person review stays **PENDING**.
- Never invent or resolve disputed banking figures; store the KFS value as printed and flag the conflict.

PENDING (record, do not block, ask when needed): product mapping of the two dataset labels to the five KFS columns;
independent verification of fact table and gold labels; sentence-transformers/PyTorch approval; semantic splitter model;
external 50 and out-of-scope 40 questions; licence check; sponsor lost-card instruction.

Status: Milestone 1 done. Benchmark Stages A, B, C done (C is PRELIMINARY, unverified labels). Milestone 4: the assistant now RUNS end to end (CLI + FastAPI) with Groq as the answer model; Groq has only been tested with a mock server (no live call yet, no key configured). Router = TF-IDF candidate (not proven on new wording); retriever = e5 (preliminary choice).
No final retrieval or chunking strategy is approved. Do not build the final search index until the owner approves.

## Practical notes

- Use `.venv` (Python 3.12). Run tests: `.venv/Scripts/python.exe -m pytest -q`.
- `tools/` keeps only `common.py` (BM25, used by the benchmark) and `build_index.py`; the old Ollama tools were removed. Originals stay in `../Project-Guidance/04-tools/`.
- Start: `python -m fab.cli ask "..."` or `python -m fab.cli serve` (see README.md).
- The shell tool fails on large heredocs; write files with the Write tool.
- The dataset has only 26 distinct core questions: never present router or retrieval scores on it as proof of handling new wording.

## Frontend requirement (APPROVED in scope; NOT started)

A local web frontend is in scope as a **new milestone after the core RAG pipeline and API contracts are stable**.
Do not build it before the data and AI milestones are done.

- Stack (proposed): React, TypeScript, Tailwind CSS, shadcn/ui. Backend: Python FastAPI over the approved RAG pipeline; LLM = Groq API.
- Sections: 1 Chat Assistant (cited answers, proper handling of unsupported questions); 2 Document Explorer (PDF, jump to cited
  page); 3 Fact Table (figures, product conditions, verification status); 4 Evaluation Dashboard; 5 System Settings (LLM status,
  models, index status, configuration).
- Rules: no backend logic in the frontend; talk to FastAPI only through documented REST APIs; design and document the API contracts
  first; keep it local, simple and banking-inspired; the dashboard shows **only real experiment results**, never placeholders.

## Multi-document library (added 2026-11-25)

The system now also supports uploaded PDFs (`fab/library/`, `/api/documents/*`; details in docs/PROGRESS.md). Rules:
- The FAB KFS remains the default scope and its code paths must not change behaviour. Uploaded documents use a separate scope (`fab/scope.py`).
- Uploaded documents are NEVER verified, reviewed or licence-approved by software; no endpoint may set those fields. Never invent approvals.
- Originals are stored read-only and apart from extracted text and embeddings; never overwrite an original. Deletion moves files to trash and needs confirmation.
- The KFS-specific parts (router, intents, product mapping, 95-figure fact table, fact-table guardrails) are not applied to uploaded documents.
- Chunking for uploaded documents is unbenchmarked and preliminary; do not claim retrieval quality for them.
- Uploads are open to anyone for now (owner decision 2026-11-25): no auth or licence gate. Keep the server on 127.0.0.1; do not expose it beyond this machine without adding authentication first.
