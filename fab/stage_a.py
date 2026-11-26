"""Benchmark Stage A: simple baselines. No LLM, no embeddings, nothing leaves the machine.

Question: how often does a simple search put an evidence PAGE in its top results?
Baselines:
  A0 random   : a random chunk (fixed seed). The floor: any method must beat it.
  A1 page     : one chunk per PDF page, ranked by BM25 (the keyword search already in tools/common.py).
  A2 fixed120 : fixed windows of 120 words (no overlap), each remembering its page, ranked by BM25.

Scored against data/relevance_labels_DRAFT.csv, which is UNVERIFIED. So every number here is "against unverified draft labels".
Questions whose label has no evidence page (the KFS is silent) are left out of the hit rates and counted separately.
Not measurable yet: right-product rate (B2), because the product mapping is PENDING.
Baselines are not trained, so using all 3,143 questions cannot leak test data; the held-out split is made before Stage B.

Run:  python -m fab.stage_a    (writes data/results/stage_A.json and stage_A.md)
"""
from __future__ import annotations

import csv
import json
import random
import sys
from collections import defaultdict

from . import config

sys.path.insert(0, str(config.ROOT / "tools"))
from common import BM25  # noqa: E402  (the existing keyword search, with its stemmer and stop words, unchanged)

KS = (1, 3, 5)


def load_pages() -> list[dict]:
    with open(config.DATA_DIR / "extraction" / "pages.jsonl", encoding="utf-8") as fh:
        return [json.loads(ln) for ln in fh]


def chunks_page(pages) -> list[dict]:
    return [dict(id=f"page{p['page']}", page=p["page"], heading=f"KFS page {p['page']}", text=p["text"]) for p in pages]


def chunks_fixed(pages, words=120) -> list[dict]:
    out = []
    for p in pages:
        toks = p["text"].split()
        for i in range(0, len(toks), words):
            out.append(dict(id=f"p{p['page']}w{i}", page=p["page"], heading=f"KFS page {p['page']}", text=" ".join(toks[i:i + words])))
    return out


def load_questions() -> list[dict]:
    qs = {}
    with open(config.ROOT.parent / "Project-Guidance" / "02-questions" / "first-task-questions.csv", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            qs[r["id"]] = r
    with open(config.DATA_DIR / "relevance_labels_DRAFT.csv", encoding="utf-8", newline="") as fh:
        labels = list(csv.DictReader(fh))
    out = []
    for l in labels:
        q = qs[l["question_id"]]
        out.append(dict(id=l["question_id"], question=q["question"], style=q["style"], intent=l["intent_name"],
                        behaviour=l["expected_behaviour"], pages={int(x) for x in l["evidence_pages"].split(";") if x}))
    return out


def evaluate(name, rank_fn, questions) -> dict:
    """rank_fn(question) -> list of pages, best first (one entry per ranked chunk)."""
    scored = [q for q in questions if q["pages"]]
    hits = {k: 0 for k in KS}
    by_intent = defaultdict(lambda: [0, 0])          # intent -> [hits@3, n]
    by_style = defaultdict(lambda: [0, 0])
    for q in scored:
        ranked = rank_fn(q["question"])
        for k in KS:
            if q["pages"] & set(ranked[:k]):
                hits[k] += 1
        h3 = bool(q["pages"] & set(ranked[:3]))
        by_intent[q["intent"]][0] += h3; by_intent[q["intent"]][1] += 1
        by_style[q["style"]][0] += h3; by_style[q["style"]][1] += 1
    n = len(scored)
    return dict(name=name, n_scored=n, n_no_evidence_page=len(questions) - n,
                **{f"page_hit@{k}": round(hits[k] / n, 4) for k in KS},
                by_intent_hit3={k: round(v[0] / v[1], 3) for k, v in sorted(by_intent.items())},
                by_style_hit3={k: round(v[0] / v[1], 3) for k, v in sorted(by_style.items())})


def run() -> dict:
    config.verify_pdf()
    pages = load_pages()
    questions = load_questions()
    results = []

    rng = random.Random(0)
    c_fixed = chunks_fixed(pages)
    results.append(evaluate("A0 random chunk (seed 0)", lambda q: [c["page"] for c in rng.sample(c_fixed, 5)], questions))

    for name, chunks in (("A1 page chunks + BM25", chunks_page(pages)), ("A2 fixed 120-word chunks + BM25", c_fixed)):
        bm = BM25(chunks)
        results.append(evaluate(name, lambda q, bm=bm: [h["page"] for h in bm.search(q, 5)], questions) | dict(n_chunks=len(chunks)))
    results[0]["n_chunks"] = len(c_fixed)
    return dict(stage="A", label_status="UNVERIFIED draft labels", questions=len(questions), results=results,
                not_measured="right-product rate (B2): product mapping PENDING; answer quality: no LLM used in this stage")


def to_markdown(res: dict) -> str:
    L = [f"# Stage A: simple baselines ({res['questions']} questions)", "",
         "Measured against **UNVERIFIED** draft labels. 'Page hit@k' = an evidence page is among the pages of the top k chunks.",
         "A page-level hit is a coarse test: it says the right page was found, not that the right product column was.", "",
         "| Baseline | Chunks | Scored | Page hit@1 | @3 | @5 |", "|---|---|---|---|---|---|"]
    for r in res["results"]:
        L.append(f"| {r['name']} | {r['n_chunks']} | {r['n_scored']} | {r['page_hit@1']:.1%} | {r['page_hit@3']:.1%} | {r['page_hit@5']:.1%} |")
    L += ["", f"Left out of the hit rates (label has no evidence page, the KFS is silent): {res['results'][0]['n_no_evidence_page']} questions.",
          f"Not measured: {res['not_measured']}.", "", "## Page hit@3 by intent", "",
          "| Intent | " + " | ".join(r["name"].split(" ")[0] for r in res["results"]) + " |", "|---|" + "---|" * len(res["results"])]
    for intent in res["results"][0]["by_intent_hit3"]:
        L.append(f"| {intent} | " + " | ".join(f"{r['by_intent_hit3'][intent]:.0%}" for r in res["results"]) + " |")
    L += ["", "## Page hit@3 by wording style", "", "| Style | " + " | ".join(r["name"].split(" ")[0] for r in res["results"]) + " |",
          "|---|" + "---|" * len(res["results"])]
    for st in res["results"][0]["by_style_hit3"]:
        L.append(f"| {st} | " + " | ".join(f"{r['by_style_hit3'][st]:.0%}" for r in res["results"]) + " |")
    return "\n".join(L) + "\n"


def main() -> None:
    res = run()
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "stage_A.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    md = to_markdown(res)
    (out / "stage_A.md").write_text(md, encoding="utf-8", newline="\n")
    config.verify_pdf()
    print(md)


if __name__ == "__main__":
    main()
