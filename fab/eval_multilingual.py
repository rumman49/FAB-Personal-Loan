"""Controlled retrieval test: the SAME 10 information needs asked in English, Hinglish and Arabic (data/eval/multilingual_questions.json).

Ground truth is the real KFS: for each need, a retrieved item is CORRECT when it is on the right page, its table row (or paragraph) carries the expected
row label, and it contains every expected figure exactly as printed. Product association: for needs about one product column, the correct item's
best-matching cell must be that product's column (Evidence.products). Nothing here calls the answer model; it measures retrieval only.

Metrics, per language and per retriever (no invented scores: every number is counted from real runs):
  source@k        the correct row/paragraph is among the top k results (k = 1, 3, 5)
  page@k          some result among the top k is on the right page
  figures@3       every expected figure appears somewhere in the text of the top 3 results
  product_ok      (product-specific needs only) the correct result's best-matching cell is the asked product's column
  consistency     share of needs whose correct item is in the top 3 in ALL THREE languages, and the average top-3 overlap with the English run
The questions were written by the AI assistant (not independent), so this is a controlled instrument, not proof of customer performance.

Run:  python -m fab.eval_multilingual [--label baseline] [--retriever e5|hybrid]   (writes data/results/multilingual_<label>.json and .md)
"""
from __future__ import annotations

import argparse
import json
import re
import statistics

from . import config

QUESTIONS = config.DATA_DIR / "eval" / "multilingual_questions.json"
LANGS = ("en", "hinglish", "ar")
LANG_NAMES = {"en": "English", "hinglish": "Hinglish", "ar": "Arabic"}


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s.replace(" ", " ")).lower()


def load_needs(which: str = "main") -> list[dict]:
    """which = "main" (the 10 needs the glossary was designed with), "holdout" (6 more, never used to tune), or "both"."""
    d = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    return d["needs"] if which == "main" else d["holdout"] if which == "holdout" else d["needs"] + d["holdout"]


def is_correct(need: dict, ev) -> bool:
    """Right page, the expected row label at the start of the item (or anywhere for running text), and every expected figure present."""
    if ev.page != need["page"]:
        return False
    text = squash(ev.text)
    label = squash(need["label"])
    if not (text.startswith(label) or (need["page"] == 6 and label in text)):
        return False
    return all(squash(f) in text for f in need["figures"])


def run_one(retriever, need: dict, lang: str, k: int = 5) -> dict:
    q = need[lang]
    res = retriever.search(q, k)
    ev = res.evidence
    rank = next((i for i, e in enumerate(ev, 1) if is_correct(need, e)), None)
    top3_text = squash(" ".join(e.text for e in ev[:3]))
    prod_ok = None
    if need["product"] and rank is not None:
        prod_ok = need["product"] in ev[rank - 1].products
    return dict(need=need["id"], lang=lang, question=q, rank=rank, page_rank=next((i for i, e in enumerate(ev, 1) if e.page == need["page"]), None),
                figures_in_top3=all(squash(f) in top3_text for f in need["figures"]), product_ok=prod_ok,
                top=[dict(chunk_id=e.chunk_id, page=e.page, products=list(e.products), head=e.text[:40], score=round(e.score, 3)) for e in ev[:5]])


def evaluate(retriever, label: str = "run", which: str = "main") -> dict:
    needs = load_needs(which)
    rows = [run_one(retriever, n, lang) for n in needs for lang in LANGS]
    summary = {}
    for lang in LANGS:
        r = [x for x in rows if x["lang"] == lang]
        n = len(r)
        prod = [x for x in r if x["product_ok"] is not None]
        ranks = [x["rank"] for x in r]
        summary[lang] = dict(
            n=n, **{f"source@{k}": sum(1 for x in ranks if x is not None and x <= k) for k in (1, 3, 5)},
            **{f"page@{k}": sum(1 for x in r if x["page_rank"] is not None and x["page_rank"] <= k) for k in (1, 3)},
            figures_at_3=sum(1 for x in r if x["figures_in_top3"]), product_ok=sum(1 for x in prod if x["product_ok"]), product_n=len(prod),
            mrr=round(sum(1 / x for x in ranks if x) / n, 3))
    by_need = {n["id"]: {x["lang"]: x for x in rows if x["need"] == n["id"]} for n in needs}
    consistent = sum(1 for d in by_need.values() if all(d[l]["rank"] is not None and d[l]["rank"] <= 3 for l in LANGS))
    overlaps = {}
    for lang in ("hinglish", "ar"):
        vals = []
        for d in by_need.values():
            a, b = {t["chunk_id"] for t in d["en"]["top"][:3]}, {t["chunk_id"] for t in d[lang]["top"][:3]}
            vals.append(len(a & b) / len(a | b) if a | b else 1.0)
        overlaps[lang] = round(statistics.mean(vals), 3)
    return dict(label=label, which=which, n_needs=len(needs), summary=summary, consistent_all_three_at_3=consistent, top3_overlap_with_english=overlaps, rows=rows)


def to_markdown(res: dict) -> str:
    n = res["n_needs"]
    L = [f"# Multilingual retrieval test: {res['label']} ({res['which']} set, {n} needs)", "",
         "Same 10 information needs in 3 languages; ground truth from the real KFS; retrieval only (no answer model). Questions were written by the AI assistant (not independent).", "",
         "| Language | source@1 | source@3 | source@5 | page@1 | page@3 | figures in top 3 | product ok | MRR |", "|---|---|---|---|---|---|---|---|---|"]
    for lang in LANGS:
        s = res["summary"][lang]
        L.append(f"| {LANG_NAMES[lang]} | {s['source@1']}/{n} | {s['source@3']}/{n} | {s['source@5']}/{n} | {s['page@1']}/{n} | {s['page@3']}/{n} | {s['figures_at_3']}/{n} | {s['product_ok']}/{s['product_n']} | {s['mrr']} |")
    o = res["top3_overlap_with_english"]
    L += ["", f"Consistency: correct row in the top 3 in ALL three languages for **{res['consistent_all_three_at_3']}/{n}** needs. Average top-3 overlap with the English run: Hinglish {o['hinglish']}, Arabic {o['ar']}.", "",
          "## Per need: rank of the correct row (blank = not in top 5)", "", "| Need | English | Hinglish | Arabic |", "|---|---|---|---|"]
    needs = {n["id"]: n for n in load_needs(res["which"])}
    for nid in needs:
        cells = [next(x for x in res["rows"] if x["need"] == nid and x["lang"] == lang)["rank"] or "-" for lang in LANGS]
        L.append(f"| {nid} {needs[nid]['topic']} | {cells[0]} | {cells[1]} | {cells[2]} |")
    miss = [x for x in res["rows"] if x["rank"] is None or x["rank"] > 3]
    if miss:
        L += ["", "## Misses (correct row not in the top 3)", ""]
        for x in miss:
            L.append(f"- {x['need']} {LANG_NAMES[x['lang']]}: `{x['question']}` -> got " + "; ".join(f"p{t['page']} {t['head']!r}" for t in x["top"][:3]))
    return "\n".join(L) + "\n"


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def figures_ok(need: dict, answer: str) -> bool:
    """Language-neutral: every NUMBER of every expected figure ("48 months" -> 48, "1.05%" -> 1.05, "2,625" -> 2625) appears in the answer.
    The unit words are not compared, because a correct Arabic answer says "48 شهرًا" and a Hinglish one "150 din". Figures with no number are
    compared as text, in English answers only."""
    from .language import digits_to_ascii
    a = digits_to_ascii(answer).replace(",", "")
    have = {m.group(0) for m in _NUM.finditer(a)}
    for f in need["figures"]:
        nums = [m.group(0).replace(",", "") for m in _NUM.finditer(f)]
        if nums:
            if not all(n in have for n in nums):
                return False
        elif squash(f) not in squash(answer) and re.search(r"[A-Za-z]", answer):
            return False
    return True


def evaluate_answers(assistant, which: str = "main", pause_s: float = 3.5) -> dict:
    """END-TO-END: every question goes through the real assistant (safety -> router -> hybrid retrieval -> Groq -> guardrails -> citations).
    This calls Groq once per question. It counts what really happened; nothing is scored by hand.
      right_answer     status ANSWERED, the cited pages include the expected page, and every expected figure appears in the answer text
      wrongly_unavailable   the model/pipeline said "not stated" / "not covered" although the information is in the KFS (status NOT_STATED or NOT_COVERED)
      blocked          a guardrail or citation check held the draft back
      service_down     Groq or the backend was unavailable (LLM_UNAVAILABLE)"""
    import time

    from .language import answer_matches
    needs = load_needs(which)
    rows = []
    for n in needs:
        for lang in LANGS:
            d = assistant.ask(n[lang]).to_dict()
            pages = sorted({c["page"] for c in d["citations"]})
            figs = figures_ok(n, d["answer"])
            rows.append(dict(need=n["id"], lang=lang, question=n[lang], status=d["status"], reason=d["refusal_reason"], pages=pages, figures_in_answer=figs,
                             page_ok=n["page"] in pages, right_answer=d["status"] == "ANSWERED" and n["page"] in pages and figs,
                             language_ok=answer_matches({"en": "en", "hinglish": "hinglish", "ar": "ar"}[lang], d["answer"]), answer=d["answer"], seconds=d["seconds"]))
            time.sleep(pause_s)                                                       # stay under the free-tier rate limit
    summary = {}
    for lang in LANGS:
        r = [x for x in rows if x["lang"] == lang]
        summary[lang] = dict(n=len(r), right_answer=sum(x["right_answer"] for x in r), page_ok=sum(x["page_ok"] for x in r), language_ok=sum(x["language_ok"] for x in r),
                             wrongly_unavailable=sum(1 for x in r if x["status"] in ("NOT_STATED", "NOT_COVERED")), blocked=sum(1 for x in r if x["status"] in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED")),
                             service_down=sum(1 for x in r if x["status"] in ("LLM_UNAVAILABLE", "FACTS_NOT_VERIFIED")), other=sum(1 for x in r if x["status"] not in ("ANSWERED", "NOT_STATED", "NOT_COVERED", "GUARDRAIL_BLOCKED", "CITATION_BLOCKED", "LLM_UNAVAILABLE", "FACTS_NOT_VERIFIED")))
    return dict(which=which, n_needs=len(needs), summary=summary, rows=rows)


def rescore_saved(which: str = "main") -> dict:
    """Re-score the SAVED answers with the current scorer, without calling Groq again."""
    path = config.DATA_DIR / "results" / f"multilingual_answers_{which}.json"
    res = json.loads(path.read_text(encoding="utf-8"))
    needs = {n["id"]: n for n in load_needs(which)}
    for x in res["rows"]:
        n = needs[x["need"]]
        x["figures_in_answer"] = figures_ok(n, x["answer"])
        x["right_answer"] = x["status"] == "ANSWERED" and n["page"] in x["pages"] and x["figures_in_answer"]
    for lang in LANGS:
        r = [x for x in res["rows"] if x["lang"] == lang]
        res["summary"][lang]["right_answer"] = sum(x["right_answer"] for x in r)
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    (config.DATA_DIR / "results" / f"multilingual_answers_{which}.md").write_text(answers_markdown(res), encoding="utf-8", newline="\n")
    return res


def answers_markdown(res: dict) -> str:
    n = res["n_needs"]
    L = [f"# End-to-end answers (real pipeline + live Groq), {res['which']} set, {n} needs x 3 languages", "",
         "right_answer = ANSWERED, expected page cited, every expected figure in the answer. Counted from real runs; not hand-scored.", "",
         "| Language | right answer | page cited ok | reply language ok | wrongly 'not stated' | blocked | service down |", "|---|---|---|---|---|---|---|"]
    for lang in LANGS:
        s = res["summary"][lang]
        L.append(f"| {LANG_NAMES[lang]} | {s['right_answer']}/{n} | {s['page_ok']}/{n} | {s['language_ok']}/{n} | {s['wrongly_unavailable']} | {s['blocked']} | {s['service_down']} |")
    bad = [x for x in res["rows"] if not x["right_answer"]]
    if bad:
        L += ["", "## Not a right answer", ""]
        L += [f"- {x['need']} {LANG_NAMES[x['lang']]} [{x['status']}{'/' + x['reason'] if x['reason'] else ''}] pages {x['pages']} figures_ok={x['figures_in_answer']}: `{x['question']}` -> {x['answer'][:110]!r}" for x in bad]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="baseline")
    ap.add_argument("--retriever", default="e5", choices=["e5", "hybrid"])
    ap.add_argument("--set", default="main", choices=["main", "holdout", "both"])
    ap.add_argument("--answers", action="store_true", help="end-to-end through the real assistant and live Groq (one call per question)")
    a = ap.parse_args()
    if a.answers:
        from .assistant import build_assistant
        res = evaluate_answers(build_assistant(), a.set)
        out = config.DATA_DIR / "results"
        (out / f"multilingual_answers_{a.set}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        md = answers_markdown(res)
        (out / f"multilingual_answers_{a.set}.md").write_text(md, encoding="utf-8", newline="\n")
        print(md)
        return
    if a.retriever == "e5":
        from .retrieval_e5 import E5Retriever
        retriever = E5Retriever()
    else:
        from .retrieval_hybrid import build_hybrid
        retriever = build_hybrid()
    res = evaluate(retriever, a.label, a.set)
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"multilingual_{a.label}_{a.set}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    md = to_markdown(res)
    (out / f"multilingual_{a.label}_{a.set}.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)


if __name__ == "__main__":
    main()
