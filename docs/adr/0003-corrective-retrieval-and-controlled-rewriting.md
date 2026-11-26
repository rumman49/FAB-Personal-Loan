# ADR-0003: Corrective retrieval and controlled query rewriting

Status: ACCEPTED. Thresholds are calibrated on the benchmark and reported with their limits.

**Controlled rewriting.** Rewriting is deterministic (no model call). It produces at most three search queries: the original, a normalised form (ASCII digits, Unicode and Arabic spelling variants, repeated-letter typos), and a canonical-English-terms query from the existing concept glossary (`fab/query.py`). Invariants are checked in code and a rewrite that breaks one is discarded: every number and currency token of the original is present; negations are kept (not, never, without, nahi, لا, بدون, ...); product names are kept. The ORIGINAL question is always searched and is the only question the answer model sees. Rewrites are never shown to the customer.

**Corrective retrieval.** After reranking, evidence is "sufficient" when the best reranked item is above a score threshold, or when it is above a lower threshold and covers most of the question's content terms and figures. If not: one corrective pass (add the rewrite queries, double the candidate pool, relax SOFT filters only) and rerank again. If the evidence is still insufficient the retriever returns `covered = False` and the existing pipeline returns NOT_COVERED without calling the model.

**Safety.** The corrective pass can only add candidates and relax soft filters. It never relaxes document, version or date filters, never changes the refusal or safety rules, and never lowers a figure, unit or product check. Abstaining is always allowed; answering without evidence is not.

**Why a threshold at all.** Without it, every question reaches the model and "not stated" depends on the model's judgment. With it, obvious misses are stopped earlier and cheaper. The cost is a possible false abstention; the benchmark reports abstention accuracy and the number of false abstentions on answerable questions, and the threshold is set so that false abstentions stay at zero on the benchmark before any abstention gain is claimed.
