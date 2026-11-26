"""Small shared types for retrieval v2."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Filter:
    """Metadata filter. HARD fields are applied as a mask BEFORE ranking and are never relaxed. SOFT fields help ranking and may be relaxed by the corrective pass.

    document_ids / versions / families  HARD: only these documents, versions or families can be returned.
    effective_on                        HARD: "as of" date (YYYY-MM-DD or YYYY-MM). For each family only the version in force on that date is searched
                                        (the newest effective_date that is not after it). A document with no effective_date is excluded when this is set.
    products / sections / pages         SOFT: a chunk matches if its product column, heading path or page matches (a chunk with no product is document-wide and matches).
    """
    document_ids: tuple[str, ...] = ()
    versions: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    effective_on: str | None = None
    products: tuple[str, ...] = ()
    sections: tuple[str, ...] = ()
    pages: tuple[int, ...] = ()

    @property
    def has_soft(self) -> bool:
        return bool(self.products or self.sections or self.pages)

    def without_soft(self) -> "Filter":
        return Filter(self.document_ids, self.versions, self.families, self.effective_on)

    def describe(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v}


@dataclass
class RagConfig:
    """Every stage is switchable so each can be measured on its own."""
    dense: bool = True
    bm25: bool = True
    rrf_k: int = 60
    pool: int = 40                    # candidates per ranking
    rewrite: bool = True              # add the normalised and canonical-term queries (the original is always used)
    product_filter: bool = True       # products named in the question become a SOFT filter
    rerank: bool = True
    rerank_top: int = 20              # parents sent to the cross-encoder
    rrf_weight_in_final: float = 0.0  # 0 = order by the reranker alone; >0 blends the fused score in
    corrective: bool = True
    min_rerank_score: float | None = None      # sufficiency threshold on the best reranked item (None = never abstain on score alone)
    min_dense_similarity: float | None = None  # sufficiency threshold used when there is no reranker
    max_ctx_parents: int = 8

    def name(self) -> str:
        parts = [p for p, on in (("dense", self.dense), ("bm25", self.bm25), ("rewrite", self.rewrite), ("rerank", self.rerank), ("corrective", self.corrective)) if on]
        return "+".join(parts) or "none"
