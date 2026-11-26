"""Train/test split of the 3,143 questions by WORDING TEMPLATE (master prompt section 12). No model, no embeddings.

Why: the dataset repeats one sentence in 5 styles x 2 product labels (and with personas). If a sentence is in training and the same sentence in
another style is in the test set, the test only measures memory. So whole templates are held out.

Template = the question with its style wrapper removed (polite / chat / worried prefixes) and the product phrase replaced by <PRODUCT>,
lower-cased. Rows of the 'informal' style (typos, no wrapper) are ALL held out in a separate test group, as the package README requires.

LIMIT FOUND (2026-11-25): a template here still carries the persona sentence ("I'm retired. ..."). Strip it and only 26 distinct CORE
questions remain in all 3,143 rows (20 of 23 intents have exactly one). So test_template rows share their core question with train rows, and
test_informal rows differ only by typos and casing. These groups test robustness to persona text and typos, NOT to new wording. A real
new-wording test cannot be made from this dataset; it needs the owner's independent 50 questions (PENDING). core_id marks the core question.

Rule (fixed, reproducible, no random generator): within each intent, templates are ordered by sha256(template); the first 25% (rounded up,
but never all of them) are test templates, the rest train. An intent with a single template keeps it in train (its informal rows still test).
Groups: train | test_template | test_informal.

Run:  python -m fab.split   (writes data/split_manifest.csv and data/split_summary.json)
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import defaultdict

from . import config

QUESTIONS = config.ROOT.parent / "Project-Guidance" / "02-questions" / "first-task-questions.csv"
PREFIXES = {"polite": "Could you help me with this? ", "chat": "Hi, quick question. ", "worried": "I'm worried about this. "}
TEST_SHARE = 0.25


def template_of(row: dict) -> str:
    q = row["question"].strip()
    pre = PREFIXES.get(row["style"], "")
    if pre and q.startswith(pre):
        q = q[len(pre):]
    prod = row["product"].strip()
    if prod:
        q = q.replace(prod, "<PRODUCT>")
    return re.sub(r"\s+", " ", q).lower()


def core_of(row: dict) -> str:
    """The question itself: last sentence of the template, with numbers as slots."""
    t = template_of(row) if row["style"] != "informal" else re.sub(r"\s+", " ", row["question"].lower().replace(row["product"].lower(), "<product>"))
    return re.sub(r"\d[\d,]*", "<n>", re.split(r"(?<=[.!])\s+", t)[-1])


def build() -> tuple[list[dict], dict]:
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    by_intent: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        if r["style"] != "informal":
            by_intent[r["intent_name"]].add(template_of(r))
    test_templates = set()
    for intent, ts in by_intent.items():
        ordered = sorted(ts, key=lambda t: hashlib.sha256(t.encode()).hexdigest())
        n_test = min(math.ceil(len(ordered) * TEST_SHARE), len(ordered) - 1)
        test_templates |= {(intent, t) for t in ordered[:n_test]}
    out = []
    for r in rows:
        if r["style"] == "informal":
            tid, group = "informal", "test_informal"
        else:
            t = template_of(r)
            tid = hashlib.sha256((r["intent_name"] + "|" + t).encode()).hexdigest()[:10]
            group = "test_template" if (r["intent_name"], t) in test_templates else "train"
        out.append(dict(question_id=r["id"], intent_name=r["intent_name"], answer_kind=r["answer_kind"], style=r["style"],
                        template_id=tid, core_id=("informal" if r["style"] == "informal" else hashlib.sha256(core_of(r).encode()).hexdigest()[:8]), split=group))
    counts = defaultdict(int)
    for o in out:
        counts[o["split"]] += 1
    cores = {(o["intent_name"], o["core_id"]) for o in out if o["core_id"] != "informal"}
    summary = dict(distinct_core_questions=len(cores), intents_with_one_core=sum(1 for i in {c[0] for c in cores} if sum(1 for c in cores if c[0] == i) == 1),
                   limit="train and test_template share core questions; test_informal differs by typos only; no unseen-wording test is possible from this dataset",
                   rule=__doc__.split("Rule (fixed")[1].split("Groups:")[0].strip(), test_share=TEST_SHARE, rows=len(out), counts=dict(counts),
                   templates_per_intent={k: len(v) for k, v in sorted(by_intent.items())},
                   test_templates_per_intent={k: sum(1 for i, _ in test_templates if i == k) for k in sorted(by_intent)})
    return out, summary


def main() -> None:
    rows, summary = build()
    with open(config.DATA_DIR / "split_manifest.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (config.DATA_DIR / "split_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8", newline="\n")
    print(summary["counts"])
    print("templates per intent:", summary["templates_per_intent"])
    print("test templates:", summary["test_templates_per_intent"])


if __name__ == "__main__":
    main()
