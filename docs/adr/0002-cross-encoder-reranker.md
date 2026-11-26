# ADR-0002: Cross-encoder reranking is built and measured, but OFF by default

Status: ACCEPTED (the stage exists and is switchable; the default is the result of the measurements below). Revisit when a GPU is available or a faster model is measured.

**Context.** The owner approved multilingual cross-encoder reranking. A cross-encoder reads the question and one candidate together, so it is more precise than comparing vectors, but it costs one model pass per candidate. This machine has a 15 W laptop CPU (Intel Core 7 150U) and no GPU.

**Measured (data/results/rag_bench_*.json; 129 KFS questions in English, Hinglish and Arabic; same candidates, retrieval only)**

| System | Recall@5 | MRR | Complete@5 | latency per question |
|---|---|---|---|---|
| e5 dense (approved baseline) | 0.900 | 0.812 | 0.867 | 39 ms |
| existing KFS hybrid (e5 + BM25 + glossary + decisive rule) | 0.952 | 0.881 | 0.924 | 38 ms |
| new hybrid + filters, no rerank | 0.929 | 0.903 | 0.895 | 84 ms |
| + `mmarco-mMiniLMv2-L12` (118 M params), 20 candidates | 0.929 | **0.804** | 0.905 | **1,212 ms** |
| + `bge-reranker-v2-m3` (568 M params), 20 candidates | 0.962 | 0.936 | 0.933 | 14,638 ms (measured while other work ran) |
| + `bge-reranker-v2-m3`, 8 candidates, machine otherwise idle | 0.948 | 0.922 | 0.924 | **9,175 ms** (p95 14,552 ms) |

- The small multilingual model is fast enough but LOWERS ranking quality on table rows (MRR 0.903 to 0.804). It helps only the nine-month introductory-rate questions (Recall@5 0.71 to 0.88).
- The large model improves ranking (MRR 0.903 to 0.922-0.936; Recall@5 +0.02 to +0.03, which is 2-3 questions of 105, so it is suggestive, not proof), but 9-15 seconds per question on this CPU is not usable for chat.

**Abstention from reranker scores (corrective retrieval).** Best reranker score separates answerable from unanswerable questions only partly: AUC 0.80 (mMARCO) and 0.89 (BGE; English 0.96, Hinglish 0.90, Arabic 0.86). Some answerable questions score as low as 0, so any threshold that abstains on the unanswerable questions would also refuse answerable ones. No threshold is approved: `min_rerank_score` is `None` (never abstain on score alone) and the benchmark reports 0 false abstentions and 0 score-based abstentions.

**Decision.**
1. `FAB_RERANKER=none` is the default. The stage is implemented (`fab/rag/rerank.py`), cached, switchable per request path, and covered by tests with a fake model.
2. If it is switched on, use `bge-m3` with a small candidate count, and expect seconds of added latency on CPU.
3. Do not use the reranker score as an abstention rule until a threshold is calibrated on an independent question set.

**Consequences.** The "reranked pipeline" in the benchmark is real and measured, and it is not the production default. The production gain comes from the other stages (hybrid candidates, parents, filters, provenance). Models are downloaded once from Hugging Face (public weights, no project data leaves the machine) and then used offline.
