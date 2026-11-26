"""Retrieval benchmark runner. Measures, for each retrieval SYSTEM, on the same questions:

  Recall@5, Recall@10      share of the question's gold evidence items found in the top 5 / 10 (averaged over questions)
  Precision@5              share of the top-5 evidence items that satisfy some gold item
  MRR                      1 / rank of the first gold item found (0 if none in the top 10)
  completeness@5           share of questions whose gold items are ALL in the top 5 (matters for multi-part questions)
  product_ok               for single-product questions: the first correct item names the asked product column
  abstain / false abstain  covered = False on unanswerable questions / on answerable ones (only when a threshold is configured)
  latency                  mean and 95th percentile milliseconds per question (retrieval only, model already loaded)

Run:  python -m fab.bench.run --label retrieval --systems e5,hybrid-existing,rag-dense,rag-hybrid,rag-rerank,rag-full
Everything is counted from real runs; nothing is estimated. Questions are AI-written (see fab/bench/dataset.py).
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import defaultdict

from .. import config
from .dataset import kfs_questions, matches, validate_kfs_gold
from .corpus import corpus_questions, load_corpus_index

K_MAX = 10


def score_question(q: dict, evidence: list, doc_key: str = "kfs") -> dict:
    ranks = []
    for g in q["gold"]:
        ranks.append(next((i for i, e in enumerate(evidence, 1) if matches(g, e)), None))
    top5 = evidence[:5]
    hit5 = sum(1 for e in top5 if any(matches(g, e) for g in q["gold"]))
    found = [r for r in ranks if r is not None]
    out = dict(
        recall5=sum(1 for r in ranks if r is not None and r <= 5) / len(ranks), recall10=sum(1 for r in ranks if r is not None and r <= 10) / len(ranks),
        precision5=hit5 / 5, mrr=(1 / min(found)) if found else 0.0,
        complete5=float(all(r is not None and r <= 5 for r in ranks)), ranks=ranks)
    if q.get("product"):
        first = next((e for e in evidence if any(matches(g, e) for g in q["gold"])), None)
        out["product_ok"] = None if first is None else float(q["product"] in first.products)
    return out


def evaluate(name: str, search, questions: list[dict], doc_key: str = "kfs") -> dict:
    rows = []
    for q in questions:
        t0 = time.perf_counter()
        res = search(q)
        ms = (time.perf_counter() - t0) * 1000
        ev = list(res.evidence)[:K_MAX]
        row = dict(id=q["id"], lang=q["lang"], category=q["category"], answerable=q["answerable"], ms=ms, covered=res.covered,
                   top=[dict(id=e.chunk_id, page=e.page, doc=e.document_id, head=e.text[:50]) for e in ev[:5]],
                   best=(res.trace or {}).get("sufficiency", {}).get("best_rerank"))
        if q["answerable"] and q["gold"]:
            row.update(score_question(q, ev, doc_key))
        rows.append(row)
    return dict(system=name, rows=rows, summary=summarise(rows))


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 4) if xs else None


def agg(rows: list[dict]) -> dict:
    ans = [r for r in rows if "recall5" in r]
    un = [r for r in rows if not r["answerable"]]
    ms = sorted(r["ms"] for r in rows)
    return dict(n_answerable=len(ans), n_unanswerable=len(un),
                recall5=_mean(r["recall5"] for r in ans), recall10=_mean(r["recall10"] for r in ans), precision5=_mean(r["precision5"] for r in ans), mrr=_mean(r["mrr"] for r in ans),
                complete5=_mean(r["complete5"] for r in ans), product_ok=_mean(r.get("product_ok") for r in ans),
                false_abstain=sum(1 for r in ans if not r["covered"]), abstained_unanswerable=sum(1 for r in un if not r["covered"]),
                ms_mean=round(statistics.mean(ms), 1) if ms else None, ms_p95=round(ms[int(0.95 * (len(ms) - 1))], 1) if ms else None)


def summarise(rows: list[dict]) -> dict:
    by_lang, by_cat = defaultdict(list), defaultdict(list)
    for r in rows:
        by_lang[r["lang"]].append(r)
        for c in r["category"]:
            by_cat[c].append(r)
    return dict(overall=agg(rows), by_lang={k: agg(v) for k, v in sorted(by_lang.items())}, by_category={k: agg(v) for k, v in sorted(by_cat.items())})


# ---------------------------------------------------------------------------------------------------------------- systems
def build_kfs_systems(names: list[str], reranker_name: str, rerank_top: int = 20):
    from ..library.embedder import E5Embedder
    from ..rag.kfs import build_kfs_index
    from ..rag.rerank import CrossEncoderReranker
    from ..rag.retriever import RagRetriever
    from ..rag.types import RagConfig
    from ..retrieval_e5 import E5Retriever
    from ..retrieval_hybrid import HybridRetriever

    e5 = E5Retriever()
    index = build_kfs_index(e5)
    emb = E5Embedder(model=e5.model)
    rr = CrossEncoderReranker(reranker_name)
    cfgs = {
        "rag-dense": RagConfig(bm25=False, rewrite=False, product_filter=False, rerank=False, corrective=False),
        "rag-bm25": RagConfig(dense=False, rewrite=False, product_filter=False, rerank=False, corrective=False),
        "rag-hybrid": RagConfig(rewrite=False, product_filter=False, rerank=False, corrective=False),
        "rag-hybrid-rewrite": RagConfig(product_filter=False, rerank=False, corrective=False),
        "rag-hybrid-filter": RagConfig(rerank=False, corrective=False),
        "rag-rerank": RagConfig(corrective=False, rerank_top=rerank_top),
        "rag-full": RagConfig(rerank_top=rerank_top),
    }
    systems = {}
    for n in names:
        if n == "e5":
            systems[n] = e5
        elif n == "hybrid-existing":
            systems[n] = HybridRetriever(e5)
        elif n in cfgs:
            systems[n] = RagRetriever(index, emb, rr if cfgs[n].rerank else None, cfgs[n], builtin=True)
        else:
            raise SystemExit(f"unknown system {n}; choose from e5, hybrid-existing, {', '.join(cfgs)}")
    return systems, index, rr


def build_corpus_systems(names: list[str], reranker_name: str):
    from ..library.embedder import E5Embedder
    from ..rag.rerank import CrossEncoderReranker
    from ..rag.retriever import RagRetriever
    from ..rag.types import RagConfig
    from ..retrieval_e5 import E5Retriever

    e5 = E5Retriever()
    emb = E5Embedder(model=e5.model)
    index, report = load_corpus_index(emb)
    rr = CrossEncoderReranker(reranker_name)
    cfgs = {
        "rag-dense": RagConfig(bm25=False, rewrite=False, product_filter=False, rerank=False, corrective=False),
        "rag-hybrid": RagConfig(rewrite=False, product_filter=False, rerank=False, corrective=False),
        "rag-hybrid-filter": RagConfig(rerank=False, corrective=False),
        "rag-rerank": RagConfig(corrective=False),
        "rag-full": RagConfig(),
    }
    systems = {n: RagRetriever(index, emb, rr if cfgs[n].rerank else None, cfgs[n]) for n in names}
    return systems, index, rr, report


def to_markdown(label: str, results: list[dict], n_q: dict) -> str:
    L = [f"# Retrieval benchmark: {label}", "", f"Questions: {n_q}. AI-written, not independent. Counted from real runs; retrieval only (no answer model).", "",
         "| System | Recall@5 | Recall@10 | Precision@5 | MRR | Complete@5 | Product ok | False abstain | Abstained (unanswerable) | ms mean | ms p95 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        o = r["summary"]["overall"]
        L.append(f"| {r['system']} | {o['recall5']} | {o['recall10']} | {o['precision5']} | {o['mrr']} | {o['complete5']} | {o['product_ok']} | {o['false_abstain']}/{o['n_answerable']} | {o['abstained_unanswerable']}/{o['n_unanswerable']} | {o['ms_mean']} | {o['ms_p95']} |")
    for title, key in (("By language (Recall@5 / MRR / Complete@5)", "by_lang"), ("By category (Recall@5 / MRR / Complete@5)", "by_category")):
        L += ["", f"## {title}", ""]
        keys = sorted({k for r in results for k in r["summary"][key]})
        L += ["| " + " | ".join(["", *[r["system"] for r in results]]) + " |", "|" + "---|" * (len(results) + 1)]
        for k in keys:
            cells = []
            for r in results:
                a = r["summary"][key].get(k)
                cells.append(f"{a['recall5']} / {a['mrr']} / {a['complete5']} (n={a['n_answerable']})" if a and a["n_answerable"] else "-")
            L.append(f"| {k} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="retrieval")
    ap.add_argument("--systems", default="e5,hybrid-existing,rag-dense,rag-hybrid,rag-rerank,rag-full")
    ap.add_argument("--reranker", default="mmarco-mminilm")
    ap.add_argument("--only-lang", default="")
    ap.add_argument("--rerank-top", type=int, default=20)
    ap.add_argument("--suite", default="kfs", choices=["kfs", "corpus"])
    a = ap.parse_args()
    names = [s for s in a.systems.split(",") if s]
    if a.suite == "kfs":
        systems, index, rr = build_kfs_systems(names, a.reranker, a.rerank_top)
        bad = validate_kfs_gold(index.parents)
        if bad:
            raise SystemExit("ground truth does not match the real KFS:\n" + "\n".join(bad))
        questions = [q for q in kfs_questions() if not a.only_lang or q["lang"] == a.only_lang]
        call = lambda q, r: r.search(q["question"], K_MAX)       # noqa: E731
    else:
        from ..rag.types import Filter
        systems, index, rr, report = build_corpus_systems(names, a.reranker)
        for r in report:
            print("ingested", r)
        questions = [q for q in corpus_questions() if not a.only_lang or q["lang"] == a.only_lang]
        call = lambda q, r: r.search(q["question"], K_MAX, (), Filter(**q["filter"]) if q.get("filter") else None)   # noqa: E731
    results = []
    for name, retr in systems.items():
        print("running", name, flush=True)
        results.append(evaluate(name, lambda q, r=retr: call(q, r), questions))
    n_q = dict(total=len(questions), answerable=sum(1 for q in questions if q["answerable"]), unanswerable=sum(1 for q in questions if not q["answerable"]))
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"rag_bench_{a.label}.json").write_text(json.dumps(dict(label=a.label, reranker=rr.name, questions=n_q, results=results), indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    md = to_markdown(a.label, results, n_q)
    (out / f"rag_bench_{a.label}.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)


if __name__ == "__main__":
    main()
