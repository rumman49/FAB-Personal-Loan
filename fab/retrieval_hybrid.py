"""Hybrid retrieval over the KFS: the approved e5 dense search plus exact-word search, with the question understood first (fab/query.py).

Same embedding model as before (intfloat/multilingual-e5-base, unchanged), same chunks ("product cell found, whole row returned": every result keeps its
row heading, all five product columns and its page). What is added, and why (root causes measured in docs/PROGRESS.md):
  * dense search on the ORIGINAL question (as before);
  * BM25 (exact words, light stemmer) over the same rows, searched with the canonical English KFS terms the question names (fab/query.py), so a
    long question with distractors ("AED 100,000 ka personal loan") or Roman-letter Hindi / Arabic wording cannot outvote the real topic, and an exact term
    such as "Sanadak" or "processing fee" cannot be missed;
  * reciprocal-rank fusion of the two rankings (k = 60), the same fusion Stage C used;
  * a "decisive match" rule: when one row heading matches the recognised concept at least 2.0x better than any other row, that row leads.
Measured choices (docs/PROGRESS.md): extra dense queries (question + terms, terms only) did not beat this and are off; a higher BM25 weight hurt and is 1.0;
the decisive ratio works at 1.5 and 2.0 and stops working at 3.0.
Evidence.products now lists the column(s) the QUESTION asked about when that column is in the row (so the answer is tied to the right product, also for
Arabic and Hinglish product names), else the best-matching column as before.
Nothing here is specific to a question; the glossary is general KFS vocabulary. No answer or figure is stored.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Sequence

import numpy as np

from .query import understand
from .retrieval import Evidence, RetrievalResult
from .retrieval_e5 import MIN_EVIDENCE_CHARS, E5Retriever

_STOP = frozenset("a an the and or of to in on for with by at from as is are was were be been it its this that these those what which who how do does did can could should would may might "
                  "my your i me we you they any all each per about into if then than so not no yes will shall also only more most less".split())
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def light_stem(t: str) -> str:
    if len(t) <= 3 or t.isdigit():
        return t
    for suf in ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "s", "e"):
        if t.endswith(suf) and len(t) - len(suf) >= (3 if suf == "s" and not t.endswith("ss") else 4):
            t = t[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
            break
    return t[:-1] if len(t) > 4 and t[-1] == t[-2] and t[-1] in "lsz" else t


def tokens(text: str) -> list[str]:
    return [light_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.4, b: float = 0.75):
        self.tf = [Counter(tokens(d)) for d in docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / max(1, len(docs))
        df = Counter(w for t in self.tf for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
        self.k1, self.b = k1, b

    def scores(self, query: str) -> list[float]:
        q = tokens(query)
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for w in q:
                f = tf.get(w)
                if f:
                    s += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * ln / self.avg))
            out.append(s)
        return out


def rrf(rankings: list[list[str]], k: int = 60, weights: list[float] | None = None) -> list[tuple[str, float]]:
    score: dict[str, float] = defaultdict(float)
    for w, r in zip(weights or [1.0] * len(rankings), rankings):
        for rank, pid in enumerate(r, 1):
            score[pid] += w / (k + rank)
    return sorted(score.items(), key=lambda t: (-t[1], t[0]))


class HybridRetriever:
    def __init__(self, e5: E5Retriever, *, expanded: bool = False, english_only: bool = False, bm25: bool = True, pool: int = 30, bm25_weight: float = 1.0, decisive_ratio: float | None = 2.0):
        self.bm25_weight = bm25_weight          # measured: raising it does NOT help (it boosts every fee row); kept at 1.0
        self.decisive_ratio = decisive_ratio    # None = off; see search()
        self.e5, self.expanded, self.english_only, self.use_bm25, self.pool = e5, expanded, english_only, bm25, pool
        self.units, self.model = e5.units, e5.model                       # shared with the library embedder and the health report
        self.min_similarity = e5.min_similarity
        self.pids = list(dict.fromkeys(u["parent"] for u in e5.units))
        self.row_products: dict[str, set[str]] = defaultdict(set)
        self.page: dict[str, int] = {}
        for u in e5.units:
            self.row_products[u["parent"]] |= set(u.get("products") or ())
            self.page.setdefault(u["parent"], u["page"])
        self.bm = BM25([e5.parents[p]["text"] for p in self.pids])

    # ---- rankings: each returns parent ids, best first (a parent is ranked by its best cell)
    def _dense(self, query: str) -> tuple[list[str], dict[str, int]]:
        sims = self.e5.similarities(query)
        order, seen, best = [], set(), {}
        for i in np.argsort(-sims)[: self.pool * 4]:
            pid = self.e5.units[int(i)]["parent"]
            if pid not in seen:
                seen.add(pid)
                order.append(pid)
                best[pid] = int(i)
            if len(order) >= self.pool:
                break
        return order, best

    def search(self, question: str, k: int = 5, products: Sequence[str] = ()) -> RetrievalResult:
        u = understand(question)
        rankings: list[list[str]] = []
        weights: list[float] = []
        order0, best0 = self._dense(question)
        rankings.append(order0)
        weights.append(1.0)
        if u.english:
            if self.expanded:
                rankings.append(self._dense(f"{question} ; {u.english}")[0])
                weights.append(1.0)
            if self.english_only:
                rankings.append(self._dense(u.english)[0])
                weights.append(1.0)
        lead = None
        terms = "; ".join(u.concepts)                                              # concept terms only: product names are in every row, so they carry no signal
        if self.use_bm25 and (terms or u.lang == "en"):                           # exact words: the canonical terms, or the English question itself
            sc = self.bm.scores(terms or question)
            top = np.argsort(-np.array(sc))[: self.pool]
            rankings.append([self.pids[i] for i in top if sc[i] > 0])
            if terms and self.decisive_ratio and len(top) > 1 and sc[top[1]] > 0 and sc[top[0]] >= self.decisive_ratio * sc[top[1]]:
                lead = self.pids[top[0]]                                           # one row heading matches the recognised concept far better than any other
            # A recognised KFS concept matches a row heading exactly: a high-precision signal, so it counts more than one dense ranking.
            weights.append(self.bm25_weight if terms else 1.0)
        out: list[Evidence] = []
        asked = set(u.products) | set(products)
        fused = rrf(rankings, weights=weights)
        if lead:
            fused = [(lead, 1.0)] + [t for t in fused if t[0] != lead]
        for pid, score in fused:
            text = self.e5.parents[pid]["text"]
            if len(text.strip()) < MIN_EVIDENCE_CHARS:
                continue                                                            # a bare heading says nothing
            in_row = asked & self.row_products[pid]
            if in_row:
                prods = tuple(sorted(in_row))                                      # the column(s) the customer asked about
            else:
                bu = best0.get(pid)
                prods = tuple(sorted(self.e5.units[bu].get("products") or ())) if bu is not None else tuple(sorted(self.row_products[pid]))
            out.append(Evidence(chunk_id=pid, text=text, page=self.page[pid], products=prods, score=round(score, 5)))
            if len(out) == k:
                break
        return RetrievalResult(out, bool(out))


def build_hybrid(**kw) -> HybridRetriever:
    return HybridRetriever(E5Retriever(), **kw)
