"""The chunk index: child chunks (e5 vectors + BM25 postings) that point at PARENTS (a whole table row or a section paragraph), with metadata masks.

A child record is a dict:
  chunk_id, parent_id, document_id, version, family, effective_date, page, locator, section, kind (table_cell | table_row | text),
  table_id, row_label, column, products (list of KFS product ids or table column names), text
A parent record is a dict: parent_id, text, page, locator, section, row_label, document_id, version, family, effective_date, kind, ocr, products.

Search runs over children (small, precise); what is returned and read by the answer model is the parent (complete row, columns together). Filters are
masks applied BEFORE ranking, so top-k is taken inside the allowed set and a filter can never push the right chunk out of the candidates.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from .bm25 import BM25
from .types import Filter


def norm_date(d: str | None) -> str:
    """'2026-11' -> '2026-11-01', '2026' -> '2026-01-01', '' -> ''. ISO strings then compare correctly as text."""
    d = (d or "").strip()[:10]
    if len(d) == 4 and d.isdigit():
        return d + "-01-01"
    if len(d) == 7:
        return d + "-01"
    return d


class ChunkIndex:
    def __init__(self, children: list[dict], parents: dict[str, dict], vectors: np.ndarray, product_namespace: str | None = None):
        if len(children) != len(vectors):
            raise ValueError(f"{len(children)} chunks but {len(vectors)} vectors")
        self.children, self.parents, self.vectors = children, parents, vectors.astype("float32") if len(vectors) else vectors
        self.n = len(children)
        self.product_namespace = product_namespace          # "kfs" = children.products are KFS product ids (P1..P5, ALL); None = no product notion
        self.children_of: dict[str, list[int]] = {}
        for i, c in enumerate(children):
            self.children_of.setdefault(c['parent_id'], []).append(i)
        col = lambda k, d="": np.array([c.get(k) if c.get(k) is not None else d for c in children], dtype=object)  # noqa: E731
        self.doc_id, self.version, self.family = col("document_id"), col("version"), col("family")
        self.eff = np.array([norm_date(c.get("effective_date")) for c in children], dtype=object)
        self.page = np.array([int(c.get("page") or 0) for c in children], dtype="int32")
        self.section = [str(c.get("section") or "").lower() for c in children]
        self.row = [str(c.get("row_label") or "").lower() for c in children]
        self.products = [tuple(p.lower() for p in (c.get("products") or ())) for c in children]
        self.bm25 = BM25([f"{c.get('section') or ''} {c.get('row_label') or ''} {c['text']}" for c in children])

    def detect_products(self, text: str) -> tuple[str, ...]:
        """Product-like table columns (e.g. Classic / Gold / Platinum) that the question names as whole words. Used as a SOFT filter for documents whose products are
        table columns. A heuristic: a column header counts only if it is not a generic word such as 'fee' or 'amount'."""
        import re

        from ..query import normalise
        if not hasattr(self, "_known"):
            self._known = sorted({p for ps in self.products for p in ps})
        t = normalise(text)
        return tuple(p for p in self._known if re.search(rf"(?<![\w]){re.escape(p)}(?![\w])", t))

    # ---------------------------------------------------------------- composition
    @classmethod
    def combine(cls, parts: Sequence["ChunkIndex"]) -> "ChunkIndex":
        parts = [p for p in parts if p.n]
        if not parts:
            return cls([], {}, np.zeros((0, 768), dtype="float32"))
        parents: dict[str, dict] = {}
        for p in parts:
            parents.update(p.parents)
        ns = {p.product_namespace for p in parts}
        return cls([c for p in parts for c in p.children], parents, np.vstack([p.vectors for p in parts]), ns.pop() if len(ns) == 1 else None)

    def documents(self) -> list[dict]:
        seen: dict[str, dict] = {}
        for c in self.children:
            seen.setdefault(str(c.get("document_id")), dict(document_id=c.get("document_id"), version=c.get("version"), family=c.get("family"), effective_date=c.get("effective_date")))
        return list(seen.values())

    # ---------------------------------------------------------------- filters
    def _versions_in_force(self, on: str) -> set[str]:
        """document ids whose version is the newest one not after `on`, per family."""
        best: dict[str, tuple[str, set[str]]] = {}
        for d in self.documents():
            eff = norm_date(d["effective_date"])
            if not eff or eff > norm_date(on):
                continue
            fam = str(d["family"] or d["document_id"])
            if fam not in best or eff > best[fam][0]:
                best[fam] = (eff, {str(d["document_id"])})
            elif eff == best[fam][0]:
                best[fam][1].add(str(d["document_id"]))
        return set().union(*(s for _, s in best.values())) if best else set()

    def mask(self, f: Filter | None, soft: bool = True) -> np.ndarray:
        m = np.ones(self.n, dtype=bool)
        if f is None or not self.n:
            return m
        if f.document_ids:
            m &= np.isin(self.doc_id, list(f.document_ids))
        if f.versions:
            m &= np.isin(self.version, list(f.versions))
        if f.families:
            m &= np.isin(self.family, list(f.families))
        if f.effective_on:
            m &= np.isin(self.doc_id, list(self._versions_in_force(f.effective_on)))
        if soft:
            if f.products:
                want = {p.lower() for p in f.products}
                m &= np.array([(not ps) or "all" in ps or bool(want & set(ps)) for ps in self.products], dtype=bool)
            if f.sections:
                wants = [s.lower() for s in f.sections]
                m &= np.array([any(w in s or w in r for w in wants) for s, r in zip(self.section, self.row)], dtype=bool)
            if f.pages:
                m &= np.isin(self.page, list(f.pages))
        return m

    # ---------------------------------------------------------------- rankings (child indexes, best first)
    def dense_scores(self, qvec: np.ndarray) -> np.ndarray:
        return self.vectors @ qvec if self.n else np.zeros(0, dtype="float32")

    @staticmethod
    def top(scores: np.ndarray, mask: np.ndarray, n: int, positive_only: bool = False) -> list[int]:
        """Indexes of the n best allowed chunks, best first. positive_only drops zero scores (a BM25 chunk with no matching word is not a candidate)."""
        if not len(scores):
            return []
        s = np.where(mask, scores, -np.inf)
        order = np.argsort(-s)[:n]
        return [int(i) for i in order if np.isfinite(s[i]) and (not positive_only or s[i] > 0)]
