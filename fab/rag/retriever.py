"""RagRetriever: the whole retrieval v2 path behind the existing `Retriever.search(question, k, products)` contract.

  rewrite -> candidates (dense e5 + BM25, both under the metadata mask) -> RRF -> parents -> cross-encoder rerank -> sufficiency -> [corrective pass] -> evidence

Returns the same RetrievalResult the pipeline already uses, so safety rules, answer guardrails and citation checks are untouched. `covered = False` (insufficient
evidence even after the corrective pass) makes the existing pipeline return NOT_COVERED without calling the answer model. Nothing here writes or invents text:
evidence is the stored parent text with its provenance.
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Sequence

import numpy as np

from ..retrieval import Evidence, RetrievalResult
from .corrective import sufficiency
from .index import ChunkIndex
from .rewrite import Rewrites, rewrite
from .types import Filter, RagConfig


def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    score: dict[str, float] = defaultdict(float)
    for r in rankings:
        for rank, pid in enumerate(r, 1):
            score[pid] += 1.0 / (k + rank)
    return sorted(score.items(), key=lambda t: (-t[1], t[0]))


class RagRetriever:
    def __init__(self, index: ChunkIndex, embedder, reranker=None, config: RagConfig | None = None, *, builtin: bool = False, default_filter: Filter | None = None):
        self.index, self.embedder, self.reranker = index, embedder, reranker
        self.cfg = config or RagConfig()
        self.builtin = builtin                      # True: evidence.document_id stays None (the KFS scope, exactly as before)
        self.default_filter = default_filter
        self.units = index.children                 # the health report counts these
        self.model = getattr(embedder, "model", None)

    # ------------------------------------------------------------------ one retrieval pass
    def _parent_order(self, child_idx: list[int]) -> list[str]:
        return list(dict.fromkeys(self.index.children[i]["parent_id"] for i in child_idx))

    def _candidates(self, question: str, rw: Rewrites, mask: np.ndarray, widen: int) -> tuple[list[str], dict[str, float], dict]:
        cfg, ix = self.cfg, self.index
        pool = cfg.pool * widen
        rankings: list[list[str]] = []
        best_dense: dict[str, float] = {}
        info: dict = {"dense": 0, "bm25": 0, "best_child": {}}
        if cfg.dense:
            for q in rw.used("original", "normalised"):
                sc = ix.dense_scores(self.embedder.encode_query(q))
                order = ix.top(sc, mask, pool)
                rankings.append(self._parent_order(order))
                for i in order:
                    pid = ix.children[i]["parent_id"]
                    if float(sc[i]) > best_dense.get(pid, -1.0):
                        best_dense[pid] = float(sc[i])
                        info["best_child"][pid] = i
                info["dense"] += 1
        if cfg.bm25:
            # The canonical terms find the topic in the KFS vocabulary; the ORIGINAL question is always searched too, because its names and figures
            # ("Falcon", "AED 129") are exactly what exact-word search is for, in any language (found by the benchmark: terms alone lost the plan name).
            terms = rw.terms() if self.index.product_namespace == "kfs" else ""      # the glossary is KFS vocabulary: on other documents it only adds noise (measured)
            qs = ([terms] if terms else []) + [rw.original]
            for q in qs:
                sc = ix.bm25.scores(q, mask)
                order = ix.top(sc, mask, pool, positive_only=True)
                if order:
                    rankings.append(self._parent_order(order))
                    info["bm25"] += 1
        fused = rrf([r for r in rankings if r], cfg.rrf_k)
        return [p for p, _ in fused], {p: s for p, s in fused}, {"rankings": len(rankings), "best_dense": best_dense, **info}

    def _rerank_text(self, pid: str) -> str:
        """What the cross-encoder reads for one parent: its text PLUS the heading path / document title it sits under. A table row such as "Monthly fee: AED 89"
        does not say WHICH plan it belongs to; the heading ("Acme Mobile Plan Falcon > Pricing") does, and the dense and BM25 stages already see it. Without it
        the reranker preferred an unrelated "Annual fee" row over the right plan (found by tests/test_e2e_ingestion_retrieval.py)."""
        p = self.index.parents[pid]
        ctx = (p.get("section") or p.get("document_title") or "").strip()
        return f"{ctx} | {p['text']}" if ctx and ctx.lower() not in p["text"].lower() else p["text"]

    def _rerank(self, question: str, pids: list[str], fused: dict[str, float]) -> tuple[list[str], dict[str, float]]:
        cfg = self.cfg
        if not (cfg.rerank and self.reranker and pids):
            return pids, {}
        top = pids[: cfg.rerank_top]
        scores = self.reranker.score(question, [self._rerank_text(p) for p in top])
        rs = dict(zip(top, scores))
        top_max = max(fused.values()) if fused else 1.0
        key = lambda p: rs[p] + cfg.rrf_weight_in_final * fused.get(p, 0.0) / top_max   # noqa: E731
        return sorted(top, key=key, reverse=True) + pids[cfg.rerank_top:], rs

    def _run(self, question: str, rw: Rewrites, f: Filter | None, widen: int) -> dict:
        mask = self.index.mask(f, soft=True)
        order, fused, info = self._candidates(question, rw, mask, widen)
        final, rs = self._rerank(question, order, fused)
        return dict(order=final, fused=fused, rerank=rs, mask_size=int(mask.sum()), asked=(f.products if f else ()), **info)

    # ------------------------------------------------------------------ the public search
    def search(self, question: str, k: int = 5, products: Sequence[str] = (), filt: Filter | None = None) -> RetrievalResult:
        t0 = time.perf_counter()
        cfg = self.cfg
        rw = rewrite(question, cfg.rewrite)
        base = filt or self.default_filter or Filter()
        auto: tuple[str, ...] = ()
        if cfg.product_filter:
            auto = (tuple(products) + tuple(rw.products)) if self.index.product_namespace == "kfs" else self.index.detect_products(question)
        prods = tuple(dict.fromkeys(tuple(base.products) + auto))
        f = Filter(base.document_ids, base.versions, base.families, base.effective_on, prods, base.sections, base.pages)
        trace: dict = dict(config=cfg.name(), rewrite=rw.trace(), filter=f.describe(), stages=[])

        run = self._run(question, rw, f, 1)
        if not run["order"] and f.has_soft:                      # a soft filter that leaves nothing is relaxed at once (hard filters never are)
            f, run = f.without_soft(), self._run(question, rw, f.without_soft(), 1)
            trace["relaxed_filter"] = "soft filter left no candidates"
        trace["stages"].append(self._stage(run))
        texts = [self.index.parents[p]["text"] for p in run["order"][:3]]
        best_rr = max(run["rerank"].values()) if run["rerank"] else None
        top_pid = run["order"][0] if run["order"] else None
        suff = sufficiency(cfg, question, texts, best_rr, run["best_dense"].get(top_pid) if top_pid else None)
        if cfg.corrective and not suff.ok:
            # corrective pass: wider pool, soft filters relaxed (hard filters are kept), then the same checks again
            f2 = f.without_soft() if f.has_soft else f
            run2 = self._run(question, rw, f2, 2)
            trace["stages"].append(self._stage(run2, corrective=True))
            texts2 = [self.index.parents[p]["text"] for p in run2["order"][:3]]
            best_rr2 = max(run2["rerank"].values()) if run2["rerank"] else None
            top2 = run2["order"][0] if run2["order"] else None
            suff2 = sufficiency(cfg, question, texts2, best_rr2, run2["best_dense"].get(top2) if top2 else None)
            trace["corrective"] = dict(before=suff.reason, after=suff2.reason, relaxed=f2 != f)
            if suff2.ok or (best_rr2 or -1e9) > (best_rr or -1e9):
                run, suff = run2, suff2
            if f2 != f and suff2.ok:
                f = f2
        pids = run["order"][: min(k, cfg.max_ctx_parents)]
        evidence = [self._evidence(p, run) for p in pids]
        covered = bool(evidence) and suff.ok
        trace.update(sufficiency=dict(ok=suff.ok, reason=suff.reason, best_rerank=suff.best_rerank, best_dense=suff.best_dense, coverage=suff.coverage),
                     mask_size=run["mask_size"], ms=round((time.perf_counter() - t0) * 1000, 1))
        return RetrievalResult(evidence, covered, trace)

    @staticmethod
    def _stage(run: dict, corrective: bool = False) -> dict:
        return dict(corrective=corrective, candidates=len(run["order"]), rankings=run["rankings"], mask=run["mask_size"],
                    top=[(p, round(run["rerank"].get(p, run["fused"].get(p, 0.0)), 4)) for p in run["order"][:5]])

    def _evidence(self, pid: str, run: dict) -> Evidence:
        p = self.index.parents[pid]
        score = run["rerank"].get(pid, run["fused"].get(pid, 0.0))
        asked = set(run.get("asked") or ())
        in_row = asked & set(p.get("products") or ())
        bc = run.get("best_child", {}).get(pid)
        products = tuple(sorted(in_row)) if in_row else (tuple(self.index.children[bc].get("products") or ()) if bc is not None else tuple(p.get("products") or ()))
        return Evidence(chunk_id=pid, text=p["text"], page=int(p.get("page") or 0), products=products, score=round(float(score), 5),
                        document_id=None if self.builtin else p.get("document_id"), document_title=None if self.builtin else p.get("document_title"),
                        document_version=None if self.builtin else p.get("version"), locator=p.get("locator"), section=p.get("section") or None,
                        row_label=p.get("row_label") or None, effective_date=p.get("effective_date"), ocr=bool(p.get("ocr")))
