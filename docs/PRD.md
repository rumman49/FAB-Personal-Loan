# PRD: Multilingual, multi-document RAG backend (v2)

Status labels: **IMPLEMENTED** (built and tested), **PLANNED** (agreed, not built), **UNVERIFIED** (built, not independently checked). Last reviewed: 2026-11-25.
BMAD mapping: this file is the PRD artifact (planning phase); `docs/ARCHITECTURE.md` + `docs/adr/` are the architecture artifacts; `docs/PROGRESS.md` is the only tracker.

## 1. Where the project is (audit, 2026-11-25)

The project began as a single-document assistant for the FAB Personal Loan KFS (Version 18). It already has: PDF extraction with product columns, a draft fact table
(UNVERIFIED), e5 dense retrieval, a KFS hybrid retriever (e5 + BM25 + RRF + a decisive-row rule + a Hinglish/Arabic concept glossary, `fab/retrieval_hybrid.py`,
`fab/query.py`), a document library for uploaded PDFs (dense retrieval only), safety rules, answer guardrails and citation checks, language handling, a FastAPI backend
and a React frontend. Groq `openai/gpt-oss-120b` generates answers.

**Gaps against the agreed scope (before this work)**

| Need | State before | Gap |
|---|---|---|
| Dense e5 | KFS and uploads | none |
| BM25 | KFS only | uploads have no sparse search |
| RRF hybrid | KFS only | uploads |
| Table-aware chunking | KFS (own extractor) and generic PDF tables | other formats; no heading path; no column/row relationships beyond text |
| Parent-child | KFS (cell -> row) | uploads return the same small chunk they matched; no heading/section parent |
| Metadata filtering | product hint only | document, version, effective date, product, section, page filters |
| Cross-encoder reranking | none | not built |
| Corrective retrieval | none (a similarity threshold was never approved) | not built |
| Controlled query rewriting | KFS glossary (`fab/query.py`) | no invariants, no variants for other documents |
| Formats | PDF only; scanned PDFs rejected | DOCX, TXT, Markdown, HTML, XLSX, CSV, OCR |
| Versions / effective dates / provenance | version label only | effective date, family, extraction method, OCR flag per chunk |
| API for Open WebUI | custom `/api/*` | OpenAI-compatible `/v1/*` |
| Benchmark | Stage A-C (KFS, AI labels); 16-need multilingual test | one reproducible benchmark that compares retrievers and measures answers |

## 2. Goals

1. Answer questions in English, Hinglish and Arabic from one or more documents with exact figures, correct product and version, and a citation to the source.
2. Abstain (not stated / refuse) when the evidence is missing. Never weaken refusal or safety rules to raise answer rates.
3. Keep the approved stack: e5 embeddings, numpy vector store (no vector database), Groq GPT-OSS-120B, existing citation/guardrail/safety code.
4. Measure everything: report real numbers, including where the new pipeline is not better.

## 3. In scope (the nine agreed strategies) and status

| # | Strategy | Status |
|---|---|---|
| 1 | Dense retrieval, multilingual e5 | IMPLEMENTED (KFS, uploads) |
| 2 | Sparse BM25 | IMPLEMENTED for KFS; PLANNED for all documents |
| 3 | Hybrid with Reciprocal Rank Fusion | IMPLEMENTED for KFS; PLANNED for all documents |
| 4 | Table-aware extraction and chunking | PARTIAL; PLANNED for all formats |
| 5 | Hierarchical parent-child retrieval | PARTIAL (KFS); PLANNED for all documents |
| 6 | Metadata filtering | PLANNED |
| 7 | Cross-encoder reranking (multilingual) | PLANNED |
| 8 | Corrective retrieval | PLANNED |
| 9 | Controlled query rewriting (English, Hinglish, Arabic) | PARTIAL (KFS glossary); PLANNED |

Out of scope: agentic RAG, knowledge-graph RAG, frontend or Open WebUI customisation, fine-tuning, changing the embedding model, vector database or answer model.

## 4. Functional requirements

- **FR1 Formats.** PDF (including scanned, through OCR), DOCX, TXT, Markdown, HTML, XLSX, CSV.
- **FR2 Registry.** Every document has an id, family, version, effective date, source format, SHA-256, provenance (original file name, upload time, extraction method, OCR used) and statuses. Duplicates are rejected by hash. Failed ingestion is reported with a reason. Documents can be reprocessed and deleted (existing safe delete).
- **FR3 Structure preserved.** Headings, page (or section/sheet) locators, tables with row labels and column headers, and conditions travel from extraction to chunk, evidence and citation.
- **FR4 Isolation.** A question is answered from one version of one document unless the caller asks for several; figures from different versions or from different loan products are never merged. Metadata filters are applied before ranking, not after.
- **FR5 Retrieval.** Dense + BM25 over child chunks, RRF fusion, parent expansion, cross-encoder rerank, corrective second pass, controlled rewriting. Each stage can be switched off so it can be measured.
- **FR6 Abstention.** If evidence is insufficient after the corrective pass the pipeline returns the existing NOT_COVERED hand-over, without calling the model.
- **FR7 API.** OpenAI-compatible `/v1/models` and `/v1/chat/completions` (streaming and non-streaming) usable by Open WebUI; the existing `/api/*` stays.
- **FR8 Evaluation.** A reproducible benchmark, one command, that compares the baselines with the new pipeline.

## 5. Non-functional requirements

- Local embedding and reranking (no document text leaves the machine except what the answer step already sends to Groq).
- CPU only (Intel Core 7 150U, 15.7 GB). Target: retrieval including rerank under about 3 s per question for a corpus of a few thousand chunks (measured, not assumed).
- Deterministic retrieval for the same input and index.
- Uploaded documents are never marked verified, reviewed or licence-approved by software.

## 6. Success measures (measured on the benchmark, reported as found)

Recall@5, Recall@10, Precision@5, MRR, retrieval completeness, answer correctness, citation accuracy, hallucination rate, abstention accuracy, latency.
No target is promised in advance. An improvement is claimed only where the measured difference is larger than the variation between repeated runs.

## 7. Risks (carried into ARCHITECTURE.md)

AI-written benchmark questions are not independent; Groq rate limits limit answer-level sample size; OCR quality for Arabic and Hindi is unproven; a CPU cross-encoder may be too slow for the largest model; the fact table is still UNVERIFIED.
