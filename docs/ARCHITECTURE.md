# Architecture: retrieval and ingestion v2

Status labels as in `docs/PRD.md`. Decisions are in `docs/adr/`. This document describes the target design and marks what exists.

## 1. Request flow

```
customer question (en / hinglish / ar)
  -> safety + refusal rules                       (IMPLEMENTED, unchanged)
  -> router, language detection                   (IMPLEMENTED, unchanged)
  -> RETRIEVAL v2                                  (this work)
       1 controlled rewrite   original + normalised + canonical English terms (invariants checked)
       2 candidates           dense e5 over CHILD chunks  +  BM25 over CHILD chunks, both under a metadata filter
       3 fuse                 Reciprocal Rank Fusion (k = 60)
       4 expand               child -> PARENT (table row with its column headers / section paragraph), de-duplicated
       5 rerank               multilingual cross-encoder on (question, parent text)
       6 sufficiency check    enough evidence?  no -> 7, yes -> 8
       7 corrective pass      rewrite terms, wider pool, relax SOFT filters; rerank again; still weak -> abstain (NOT_COVERED)
       8 evidence             parents with full provenance
  -> prompt, Groq gpt-oss-120b                     (IMPLEMENTED, unchanged)
  -> sentence screen, guardrails, citation check   (IMPLEMENTED, unchanged; Source line from evidence provenance)
  -> answer + citations + evidence map
```

## 2. Data model

**Document** (registry): `document_id, family, version, effective_date, source_format, sha256, original_name, uploaded_at, extraction_method, ocr_used, statuses`.
**Page / locator**: PDFs use real page numbers. Formats without pages use an ordinal *section* (DOCX/HTML/TXT/Markdown: by top-level heading; XLSX: one per sheet; CSV: one) and a readable `locator` ("Sheet Fees, rows 2-9", "Section 3: Fees"). The citation shows the locator; nothing is called a page that is not one.
**Child chunk** (embedded and BM25-indexed): `chunk_id, parent_id, document_id, version, effective_date, family, page, locator, section_path, kind (table_cell | table_row | text), table_id, row_label, column, products, text`.
Child text carries its context in front ("section | row label | column header: cell") so a small cell is understandable alone. This is the same idea as the approved KFS "product cell found, whole row returned" design.
**Parent**: the whole table row (all columns together, so product columns and conditions stay together) or a paragraph window (about 150 words) of the same section. The parent is what the answer model sees and what is cited.
**Provenance** is copied unchanged from extraction to chunk to evidence to citation: document id and version, page or locator, table id, row label, extraction method, OCR flag, source span.

## 3. Components

| Component | Where | Status |
|---|---|---|
| e5 dense (shared model) | `fab/retrieval_e5.py`, `fab/library/embedder.py` | IMPLEMENTED |
| BM25, RRF, KFS hybrid + concept glossary | `fab/retrieval_hybrid.py`, `fab/query.py` | IMPLEMENTED (KFS only); kept as the "existing hybrid" benchmark baseline |
| Unified chunk index with metadata filters | `fab/rag/index.py`, `fab/rag/types.py` | IMPLEMENTED, tested (`tests/test_rag_core.py`) |
| Retriever, every stage switchable | `fab/rag/retriever.py` | IMPLEMENTED, tested, benchmarked |
| BM25 over child chunks, RRF | `fab/rag/bm25.py`, `retriever.py` | IMPLEMENTED (all documents) |
| Parent-child chunks, table-aware | `fab/ingest/chunker.py` (generic-2), `fab/rag/kfs.py` | IMPLEMENTED (uploads); KFS reuses its existing cell -> row chunks |
| Cross-encoder reranker | `fab/rag/rerank.py` | IMPLEMENTED and measured; OFF by default (ADR-0002: too slow on this CPU) |
| Sufficiency + corrective pass | `fab/rag/corrective.py` | IMPLEMENTED; abstention threshold NOT enabled (no safe threshold found, ADR-0002); the soft-filter relaxation part is active |
| Controlled rewriting | `fab/rag/rewrite.py` | IMPLEMENTED (normalised variant active; canonical-terms query only for the KFS) |
| Format extractors and OCR | `fab/ingest/` | IMPLEMENTED: PDF, DOCX, TXT, Markdown, HTML, XLSX, CSV; OCR through EasyOCR (Tesseract if installed) |
| Library: formats, effective date, locator citations | `fab/library/`, `fab/citations.py` | IMPLEMENTED, tested |
| OpenAI-compatible API | `fab/openai_api.py`, `docs/openai-compatible-api.md` | IMPLEMENTED, tested with a fake model; NOT tried with Open WebUI itself |
| Benchmark | `fab/bench/`, `data/eval/`, `data/results/rag_*` | IMPLEMENTED (retrieval and answer level) |

Defaults today: the KFS still uses the existing hybrid retriever (`FAB_RETRIEVER=hybrid`) because the benchmark shows no clear win for the unified path on the KFS; the reranker is off; see docs/PROGRESS.md for the measurements and the default for uploaded documents.

## 4. Isolation rules

1. `document_ids`, `versions`, `effective_on` and `families` are HARD filters, applied as a mask before any ranking. Nothing outside the mask can be returned.
2. `products`, `sections` and `pages` are SOFT filters: used in the first pass, relaxed only by the corrective pass, and the relaxation is logged.
3. If the caller names several versions, evidence from each is returned with its own version, and the prompt (existing) forbids mixing figures.
4. The built-in KFS and uploaded documents are separate scopes (existing rule); they are not mixed in one question.

## 5. What does not change

Embedding model (e5), numpy vectors on disk (no vector database; a database is justified only above roughly 100,000 chunks, see ADR-0001), Groq gpt-oss-120b, safety rules, answer guardrails, sentence screen, citation validation, language layer, fact table (UNVERIFIED), the safe-delete and duplicate-hash rules.

## 6. Production-readiness risks

1. Benchmark questions are AI-written. They measure regressions and differences between pipelines, not customer performance.
2. Answer-level metrics need live Groq calls; the free tier rate-limits, so the answer-level sample is small and rate-limited calls are reported, not hidden.
3. OCR accuracy for Arabic and Hindi scans is unproven until measured on real scans.
4. A large cross-encoder on CPU is slow; the chosen model is a measured trade-off (ADR-0002).
5. The KFS fact table and any new document remain UNVERIFIED; the abstention threshold is calibrated on the same AI-written set.
6. numpy brute-force search is fine for thousands of chunks; it is not designed for a large corpus.
