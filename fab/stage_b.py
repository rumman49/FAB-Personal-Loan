"""Benchmark Stage B: compare chunking methods with FIGURE-LEVEL scoring. Retrieval is held fixed (BM25, tools/common.py);
no LLM, no embeddings. Stage C changes the retrieval.

Figure-level scoring (owner-approved 2026-11-24, replaces Stage A's page-level scoring):
  A returned chunk "covers" an evidence fact when it contains that fact's exact source text (spaces ignored) AND, for chunkers that
  know products, sits under that fact's own product column (facts tagged ALL or ILLUSTRATION need no product).
  Evidence facts come from data/relevance_labels_DRAFT.csv, which is UNVERIFIED. So all numbers are "against unverified draft labels".

Reported per chunker:
  fact_coverage   : share of the 95 facts that the chunker can hold whole, in a chunk of the right product (a ceiling for every score)
  fact_hit@k      : share of questions where some evidence fact is covered by the top-k returned chunks
  fact_recall@5   : average share of a question's evidence facts covered by the top-5 chunks
  ctx_chars@3     : average characters in the top-3 chunks. A bigger context makes hitting easier, so read hit rates next to it
  floor           : the same chunks ranked at random (seed 0)

Not run: semantic chunking (needs a splitter model: PENDING). Not measurable yet: right-product rate for the dataset's two product
labels (mapping PENDING); the product check here is each fact's own KFS column, not the dataset label.

Run:  python -m fab.stage_b   (writes data/results/stage_B.json and stage_B.md)
"""
from __future__ import annotations

import csv
import json
import random
import re
import sys
from collections import defaultdict

from . import config
from .facts import build_rows

sys.path.insert(0, str(config.ROOT / "tools"))
from common import BM25  # noqa: E402

KS = (1, 3, 5)
PRODUCT_IDS = ("P1", "P2", "P3", "P4", "P5")
SHORT = {"P1": "Salary Transfer Loan", "P2": "Salary Transfer Loan employer not on approved list",
         "P3": "New to Country Employment Loan", "P4": "Rental Assignment Loan", "P5": "Fixed Deposit Loan"}
PAGE3_TEXT_FROM_Y = 284     # on page 3 the table ends here; below it is running text that PyMuPDF's grid also swallowed


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s).replace("’", "'")


def load():
    ex = config.DATA_DIR / "extraction"
    pages = [json.loads(ln) for ln in open(ex / "pages.jsonl", encoding="utf-8")]
    rows = json.load(open(ex / "tables.json", encoding="utf-8"))["rows"]
    return pages, rows


def table_rows(rows):
    """Real data rows of the five-column table: header rows and the page-3 running text are removed."""
    out = [r for r in rows if r["page"] == 5]                      # fee table rows (label + text, products = ALL)
    for page in (1, 2, 3):
        pr = [r for r in rows if r["page"] == page]
        head = next(r for r in pr if r["row_label"] == "Personal Loan")
        bottom = max(c["bbox"][3] for c in head["cells"])
        for r in pr:
            if r["row_y"] < bottom or (page == 3 and r["row_y"] >= PAGE3_TEXT_FROM_Y):
                continue
            out.append(r)
    return out


def text_blocks(pages):
    """Paragraph blocks for the parts that are not a table row (pages 4 and 6, and the running text on page 3)."""
    out = []
    for p in pages:
        for b in p["blocks"]:
            if p["page"] in (4, 6) or (p["page"] == 3 and b["bbox"][1] >= PAGE3_TEXT_FROM_Y):
                out.append(dict(page=p["page"], text=b["text"]))
    return out


# ------------------------------------------------------------------ the chunkers
def chunk_page(pages, rows):
    return [dict(id=f"page{p['page']}", page=p["page"], heading=f"KFS page {p['page']}", text=p["text"], products=None) for p in pages]


def chunk_fixed(words):
    def f(pages, rows):
        out = []
        for p in pages:
            toks = p["text"].split()
            for i in range(0, len(toks), words):
                out.append(dict(id=f"p{p['page']}w{i}", page=p["page"], heading=f"KFS page {p['page']}", text=" ".join(toks[i:i + words]), products=None))
        return out
    return f


def chunk_row(pages, rows):
    """Table-aware: one chunk per table row (all five products together) + text blocks."""
    out = [dict(id=f"T{r['page']}-{r['row_y']}", page=r["page"], heading=r["row_label"] or "continued row",
                text=" | ".join(f"{'/'.join(c['products'])}: {c['text']}" for c in r["cells"]), products=None) for r in table_rows(rows)]
    out += [dict(id=f"B{n}", page=b["page"], heading=f"KFS page {b['page']}", text=b["text"], products=None) for n, b in enumerate(text_blocks(pages))]
    return out


def _cells(rows):
    for r in table_rows(rows):
        for c in r["cells"]:
            yield r, c


def chunk_cell(pages, rows):
    """Product-aware: one chunk per table cell, with the row label and product name in front, tagged with its product(s)."""
    out = []
    for r, c in _cells(rows):
        names = " and ".join(SHORT.get(p, "all products") for p in c["products"])
        out.append(dict(id=f"C{r['page']}-{r['row_y']}-{c['products'][0]}", page=r["page"], heading=f"{r['row_label']} {names}".strip(),
                        text=f"{r['row_label']} - {names}: {c['text']}", products=set(c["products"]),
                        parent=f"T{r['page']}-{r['row_y']}"))
    out += [dict(id=f"B{n}", page=b["page"], heading=f"KFS page {b['page']}", text=b["text"], products=None, parent=f"B{n}") for n, b in enumerate(text_blocks(pages))]
    return out


def parents_for_cells(pages, rows):
    """Parent text for the hierarchical variant: the whole row (all products); text blocks are their own parent."""
    par = {f"T{r['page']}-{r['row_y']}": dict(text=" | ".join(f"{'/'.join(c['products'])}: {c['text']}" for c in r["cells"]), products=set(PRODUCT_IDS))
           for r in table_rows(rows)}
    par.update({f"B{n}": dict(text=b["text"], products=None) for n, b in enumerate(text_blocks(pages))})
    return par


CHUNKERS = [("B1 page", chunk_page), ("B2 fixed 60 words", chunk_fixed(60)), ("B3 fixed 120 words", chunk_fixed(120)),
            ("B4 table row (table-aware)", chunk_row), ("B5 product cell (product-aware)", chunk_cell)]
HIER = "B6 product cell -> row parent (product-aware hierarchical)"


# ------------------------------------------------------------------ scoring
def covers(chunk, fact) -> bool:
    if fact["_sq"] not in squash(chunk["text"]):
        return False
    prods = chunk.get("products")
    return prods is None or fact["product_id"] not in PRODUCT_IDS or fact["product_id"] in prods


def load_questions():
    with open(config.ROOT.parent / "Project-Guidance" / "02-questions" / "first-task-questions.csv", encoding="utf-8", newline="") as fh:
        qs = {r["id"]: r for r in csv.DictReader(fh)}
    with open(config.DATA_DIR / "relevance_labels_DRAFT.csv", encoding="utf-8", newline="") as fh:
        labels = list(csv.DictReader(fh))
    return [dict(id=l["question_id"], question=qs[l["question_id"]]["question"], style=qs[l["question_id"]]["style"], intent=l["intent_name"],
                 facts=[x for x in l["relevant_fact_ids"].split(";") if x]) for l in labels]


def evaluate(name, chunks, rank, questions, facts_by_id, all_facts, floor_rng=None) -> dict:
    """rank(question) -> list of returned chunks (best first). Returns the metrics."""
    coverage = sum(any(covers(c, f) for c in chunks) for f in all_facts) / len(all_facts)
    scored = [q for q in questions if q["facts"]]
    hit = {k: 0 for k in KS}
    recall5, ctx3 = 0.0, 0.0
    by_intent = defaultdict(lambda: [0, 0])
    for q in scored:
        ev = [facts_by_id[i] for i in q["facts"]]
        ranked = rank(q["question"])
        for k in KS:
            if any(covers(c, f) for c in ranked[:k] for f in ev):
                hit[k] += 1
        recall5 += sum(any(covers(c, f) for c in ranked[:5]) for f in ev) / len(ev)
        ctx3 += sum(len(c["text"]) for c in ranked[:3])
        h3 = any(covers(c, f) for c in ranked[:3] for f in ev)
        by_intent[q["intent"]][0] += h3
        by_intent[q["intent"]][1] += 1
    n = len(scored)
    return dict(name=name, chunks=len(chunks), n_scored=n, fact_coverage=round(coverage, 4),
                **{f"fact_hit@{k}": round(hit[k] / n, 4) for k in KS}, **{"fact_recall@5": round(recall5 / n, 4), "ctx_chars@3": round(ctx3 / n)},
                by_intent_hit3={k: round(v[0] / v[1], 3) for k, v in sorted(by_intent.items())})


def run() -> dict:
    config.verify_pdf()
    pages, rows = load()
    all_facts = build_rows()
    for f in all_facts:
        f["_sq"] = squash(f["source_text"])
    facts_by_id = {f["fact_id"]: f for f in all_facts}
    questions = load_questions()
    results, floors = [], []
    for name, fn in CHUNKERS:
        chunks = fn(pages, rows)
        bm = BM25(chunks)
        results.append(evaluate(name, chunks, lambda q, bm=bm: bm.search(q, 5), questions, facts_by_id, all_facts))
        rng = random.Random(0)
        floors.append(evaluate(name + " [random floor]", chunks, lambda q, c=chunks, r=rng: r.sample(c, 5), questions, facts_by_id, all_facts))
    # hierarchical: rank product cells, return their (deduplicated) parent rows
    chunks, parents = chunk_cell(pages, rows), parents_for_cells(pages, rows)
    bm = BM25(chunks)

    def rank_hier(q):
        out, seen = [], set()
        for h in bm.search(q, 25):
            if h["parent"] not in seen:
                seen.add(h["parent"])
                out.append(dict(parents[h["parent"]], id=h["parent"], page=h["page"]))
            if len(out) == 5:
                break
        return out
    parent_chunks = [dict(p, id=k) for k, p in parents.items()]
    r = evaluate(HIER, parent_chunks, rank_hier, questions, facts_by_id, all_facts)
    r["chunks"] = f"{len(chunks)} children / {len(parents)} parents"
    results.append(r)
    n_nofact = sum(1 for q in questions if not q["facts"])
    return dict(stage="B", scoring="figure-level", label_status="UNVERIFIED draft labels", questions=len(questions), n_facts=len(all_facts),
                questions_without_evidence_fact=n_nofact, results=results, floors=floors,
                not_run="semantic chunking (splitter model PENDING)",
                not_measured="right-product rate against the dataset's two product labels (mapping PENDING); answer quality (no LLM in this stage)")


def to_markdown(res) -> str:
    L = [f"# Stage B: chunking methods, figure-level scoring ({res['questions']} questions, {res['n_facts']} facts)", "",
         "Retrieval fixed: BM25. Scored against **UNVERIFIED** draft labels. A hit needs the chunk to contain the evidence fact's exact source",
         "text (and sit under the fact's own product column for product-aware chunkers).", "",
         "| Chunker | Chunks | Fact coverage | Fact hit@1 | @3 | @5 | Recall@5 | Context chars @3 |", "|---|---|---|---|---|---|---|---|"]
    for r in res["results"]:
        L.append(f"| {r['name']} | {r['chunks']} | {r['fact_coverage']:.0%} | {r['fact_hit@1']:.1%} | {r['fact_hit@3']:.1%} | {r['fact_hit@5']:.1%} | {r['fact_recall@5']:.1%} | {r['ctx_chars@3']} |")
    L += ["", "Random floor (same chunks, random order):", "", "| Chunker | Hit@1 | @3 | @5 |", "|---|---|---|---|"]
    for r in res["floors"]:
        L.append(f"| {r['name']} | {r['fact_hit@1']:.1%} | {r['fact_hit@3']:.1%} | {r['fact_hit@5']:.1%} |")
    L += ["", f"Scored: {res['results'][0]['n_scored']} questions with at least one evidence fact; {res['questions_without_evidence_fact']} questions with none are left out.",
          f"Not run: {res['not_run']}. Not measured: {res['not_measured']}.", "", "## Fact hit@3 by intent", "",
          "| Intent | " + " | ".join(r["name"].split(" ")[0] for r in res["results"]) + " |", "|---|" + "---|" * len(res["results"])]
    for intent in res["results"][0]["by_intent_hit3"]:
        L.append(f"| {intent} | " + " | ".join(f"{r['by_intent_hit3'].get(intent, 0):.0%}" for r in res["results"]) + " |")
    return "\n".join(L) + "\n"


def main() -> None:
    res = run()
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "stage_B.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    md = to_markdown(res)
    (out / "stage_B.md").write_text(md, encoding="utf-8", newline="\n")
    config.verify_pdf()
    print(md)


if __name__ == "__main__":
    main()
