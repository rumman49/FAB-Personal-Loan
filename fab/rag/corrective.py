"""Sufficiency check for corrective retrieval (ADR-0003).

`sufficiency` looks at what retrieval found and decides whether it is enough to answer from. It can only say "not enough"; it never says "answer anyway".
Two signals, both measured on the benchmark before any threshold is set:
  best reranker score   how well the best parent answers the question according to the cross-encoder
  term coverage         share of the question's content words (and numbers) that appear in the top evidence; an answerable question usually has most of
                        its words in its evidence, an off-topic one does not
With no threshold configured the check never blocks (the model's own "not stated" answer and the existing guardrails stay the only abstention).
"""
from __future__ import annotations

from dataclasses import dataclass

from .bm25 import tokens
from .types import RagConfig


@dataclass
class Sufficiency:
    ok: bool
    reason: str
    best_rerank: float | None
    best_dense: float | None
    coverage: float | None


def coverage(question: str, texts: list[str]) -> float | None:
    """Share of the question's content tokens found in the evidence texts (None when the question has no Latin/Arabic content token)."""
    q = set(tokens(question))
    if not q:
        return None
    have = set(t for x in texts for t in tokens(x))
    return len(q & have) / len(q)


def sufficiency(cfg: RagConfig, question: str, texts: list[str], best_rerank: float | None, best_dense: float | None) -> Sufficiency:
    cov = coverage(question, texts[:3])
    if not texts:
        return Sufficiency(False, "no_candidates", best_rerank, best_dense, cov)
    if cfg.rerank and cfg.min_rerank_score is not None and best_rerank is not None:
        ok = best_rerank >= cfg.min_rerank_score
        return Sufficiency(ok, "rerank_score_ok" if ok else "rerank_score_below_threshold", best_rerank, best_dense, cov)
    if cfg.min_dense_similarity is not None and best_dense is not None:
        ok = best_dense >= cfg.min_dense_similarity
        return Sufficiency(ok, "dense_ok" if ok else "dense_below_threshold", best_rerank, best_dense, cov)
    return Sufficiency(True, "no_threshold_configured", best_rerank, best_dense, cov)
