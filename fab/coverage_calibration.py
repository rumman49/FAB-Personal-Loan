"""How well can the e5 retriever's top similarity tell "the KFS answers this" from "the KFS is silent"?

Two groups of dataset questions, both labelled by the UNVERIFIED draft labels:
  answerable : questions whose label has evidence facts (2,799)
  silent     : questions labelled NOT_STATED_HANDOFF (part_payment, vat_on_fees; 80). Small, and only two wordings, so this is a weak test.
No threshold is chosen or saved here. The out-of-scope probes the owner must supply (D1) are the proper test and do not exist yet.
Out-of-scope TOPICS (other banks, other products) are mostly stopped earlier by fab/safety.py, not by similarity.

Run:  python -m fab.coverage_calibration   (writes data/results/coverage.md)
"""
from __future__ import annotations

import csv

import numpy as np

from . import config
from .retrieval_e5 import E5Retriever
from .split import QUESTIONS


def run() -> dict:
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        qs = {r["id"]: r["question"] for r in csv.DictReader(fh)}
    with open(config.DATA_DIR / "relevance_labels_DRAFT.csv", encoding="utf-8", newline="") as fh:
        labels = list(csv.DictReader(fh))
    ret = E5Retriever()
    top = {}
    texts = list(dict.fromkeys(qs[l["question_id"]] for l in labels))
    sims = ret.model.encode(["query: " + t for t in texts], batch_size=32, normalize_embeddings=True, show_progress_bar=False) @ ret.doc_vecs.T
    top = dict(zip(texts, sims.max(axis=1)))
    ans = np.array([top[qs[l["question_id"]]] for l in labels if l["relevant_fact_ids"]])
    sil = np.array([top[qs[l["question_id"]]] for l in labels if l["expected_behaviour"] == "NOT_STATED_HANDOFF"])
    # AUC: chance that a random answerable question has a higher top similarity than a random silent one
    auc = float((ans[:, None] > sil[None, :]).mean() + 0.5 * (ans[:, None] == sil[None, :]).mean())
    grid = []
    for t in np.round(np.arange(0.70, 0.90, 0.02), 2):
        grid.append(dict(threshold=float(t), answerable_kept=round(float((ans >= t).mean()), 3), silent_refused=round(float((sil < t).mean()), 3)))
    return dict(n_answerable=len(ans), n_silent=len(sil), auc=round(auc, 3),
                answerable_pct={p: round(float(np.percentile(ans, p)), 3) for p in (5, 25, 50, 75, 95)},
                silent_pct={p: round(float(np.percentile(sil, p)), 3) for p in (5, 25, 50, 75, 95)}, grid=grid)


def to_markdown(r) -> str:
    L = ["# Can similarity decide 'not covered'? (e5, product cell -> row)", "",
         "PRELIMINARY. Silent group = 80 questions with only two wordings (part payment, VAT), labelled by UNVERIFIED drafts. No threshold is chosen.", "",
         f"Answerable questions: {r['n_answerable']}. Silent questions: {r['n_silent']}. "
         f"AUC = {r['auc']} (0.5 = no better than chance, 1.0 = perfect separation).", "",
         "| Percentile | Answerable top similarity | Silent top similarity |", "|---|---|---|"]
    for p in r["answerable_pct"]:
        L.append(f"| {p} | {r['answerable_pct'][p]} | {r['silent_pct'][p]} |")
    L += ["", "| Threshold | Answerable questions kept | Silent questions refused |", "|---|---|---|"]
    L += [f"| {g['threshold']} | {g['answerable_kept']:.1%} | {g['silent_refused']:.1%} |" for g in r["grid"]]
    return "\n".join(L) + "\n"


def main() -> None:
    r = run()
    md = to_markdown(r)
    (config.DATA_DIR / "results" / "coverage.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)


if __name__ == "__main__":
    main()
