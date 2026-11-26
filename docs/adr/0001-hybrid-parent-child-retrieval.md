# ADR-0001: One hybrid, parent-child retrieval path for every document

Status: ACCEPTED (owner approved the nine strategies on 2026-11-25). Conflicts with earlier decisions: none; the approval rule in CLAUDE.md is satisfied by that approval.

**Context.** The KFS had its own hybrid retriever; uploaded documents had dense search only. Two code paths means two behaviours and no fair comparison.

**Decision.** One index type (`fab/rag/index.py`) for both. Child chunks are embedded (e5, unchanged) and BM25-indexed; the answer model receives the PARENT (table row or section paragraph). Dense and BM25 rankings are fused with Reciprocal Rank Fusion (k = 60, the value Stage C used). Metadata filters are masks applied before ranking. Vectors stay in numpy files; no vector database.

**Why not a vector database.** The corpus is a few thousand chunks; brute-force cosine over a float32 matrix is milliseconds; a database adds a service, a migration and a failure mode. Revisit above about 100,000 chunks or when concurrent writers are needed.

**Why keep the existing KFS hybrid as a baseline.** It is measured in the benchmark so the new path is judged against it, not against a straw man.

**Consequences.** The KFS index is built from the existing e5 units and cached vectors (no re-embedding, no model change). Old uploaded documents chunked with `generic-1` are reported STALE and can be reprocessed.
