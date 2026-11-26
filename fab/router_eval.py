"""Compare router candidates on the template split. Train on `train` only; report on `test_template` and `test_informal`.

READ THIS FIRST: the whole dataset has only 26 distinct core questions (20 of 23 intents have exactly one). The test groups therefore measure
robustness to persona text and typos, NOT understanding of new wording. High scores here are expected and are NOT evidence of ready routing.
The real test is the owner's independent 50 questions (criterion E2, PENDING). Nothing here is tuned on the test groups.

Run:  python -m fab.router_eval   (writes data/results/router.json and router.md)
"""
from __future__ import annotations

import csv
import json
import time
from collections import Counter

from sklearn.metrics import precision_recall_fscore_support

from . import config
from .router import RuleRouter, TfidfRouter, kind_by_intent
from .split import QUESTIONS


def load():
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        qs = {r["id"]: r for r in csv.DictReader(fh)}
    with open(config.DATA_DIR / "split_manifest.csv", encoding="utf-8", newline="") as fh:
        man = list(csv.DictReader(fh))
    groups = {"train": [], "test_template": [], "test_informal": []}
    for m in man:
        groups[m["split"]].append((qs[m["question_id"]]["question"], m["intent_name"], m["style"]))
    return groups


def score(name, group, preds, truth, kinds):
    labels = sorted(set(truth))
    p, r, f, _ = precision_recall_fscore_support(truth, preds, labels=labels, average="macro", zero_division=0)
    acc = sum(a == b for a, b in zip(preds, truth)) / len(truth)
    kind_acc = sum(kinds.get(a) == kinds.get(b) for a, b in zip(preds, truth)) / len(truth)
    errors = Counter((t, p) for t, p in zip(truth, preds) if t != p)
    per_class = {}
    for lab in labels:
        tot = sum(1 for t in truth if t == lab)
        per_class[lab] = round(sum(1 for t, p in zip(truth, preds) if t == lab and p == lab) / tot, 3)
    return dict(router=name, group=group, n=len(truth), accuracy=round(acc, 4), answer_kind_accuracy=round(kind_acc, 4),
                macro_precision=round(float(p), 4), macro_recall=round(float(r), 4), macro_f1=round(float(f), 4),
                n_errors=sum(errors.values()), top_confusions=[dict(true=t, predicted=p, count=c) for (t, p), c in errors.most_common(8)],
                per_intent_recall=per_class)


def run() -> dict:
    g = load()
    kinds = kind_by_intent()
    tr_q, tr_y = [x[0] for x in g["train"]], [x[1] for x in g["train"]]
    t0 = time.perf_counter()
    tfidf = TfidfRouter().fit(tr_q, tr_y)
    fit_s = time.perf_counter() - t0
    rules = RuleRouter()
    results = []
    for gname in ("train", "test_template", "test_informal"):
        qs, ys = [x[0] for x in g[gname]], [x[1] for x in g[gname]]
        t0 = time.perf_counter()
        rp = [rules.predict_intent(q) for q in qs]
        rule_ms = (time.perf_counter() - t0) / len(qs) * 1000
        t0 = time.perf_counter()
        tp = tfidf.predict_many(qs)
        tf_ms = (time.perf_counter() - t0) / len(qs) * 1000
        a = score("rules", gname, rp, ys, kinds); a["ms_per_question"] = round(rule_ms, 3)
        b = score("tfidf+logreg", gname, tp, ys, kinds); b["ms_per_question"] = round(tf_ms, 3)
        results += [a, b]
    # informal rows by style are one style; add a view of how many rules fall back to UNKNOWN on informal text
    unknown_informal = sum(1 for q, _, _ in g["test_informal"] if rules.predict_intent(q) == "UNKNOWN")
    return dict(caveat="26 distinct core questions in the whole dataset; scores show robustness to persona text and typos only; E2 (independent 50) PENDING",
                tfidf_fit_seconds=round(fit_s, 2), rules_unknown_on_informal=unknown_informal, results=results)


def to_markdown(res) -> str:
    L = ["# Router candidates on the template split", "", f"**{res['caveat']}.**", "",
         "Nothing was tuned on the test groups. No router is chosen.", "",
         "| Router | Group | n | Intent accuracy | Answer-kind accuracy | Macro P | Macro R | Macro F1 | Errors |", "|---|---|---|---|---|---|---|---|---|"]
    for r in res["results"]:
        L.append(f"| {r['router']} | {r['group']} | {r['n']} | {r['accuracy']:.1%} | {r['answer_kind_accuracy']:.1%} | {r['macro_precision']:.3f} | {r['macro_recall']:.3f} | {r['macro_f1']:.3f} | {r['n_errors']} |")
    L += ["", f"Rule router: {res['rules_unknown_on_informal']} informal questions matched no rule (UNKNOWN). TF-IDF fit time: {res['tfidf_fit_seconds']} s.", ""]
    for r in res["results"]:
        if r["group"] != "train" and r["top_confusions"]:
            L += [f"### Main errors: {r['router']} on {r['group']}", "", "| True intent | Predicted | Count |", "|---|---|---|"]
            L += [f"| {c['true']} | {c['predicted']} | {c['count']} |" for c in r["top_confusions"]] + [""]
    return "\n".join(L) + "\n"


def main() -> None:
    res = run()
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "router.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    md = to_markdown(res)
    (out / "router.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)


if __name__ == "__main__":
    main()
