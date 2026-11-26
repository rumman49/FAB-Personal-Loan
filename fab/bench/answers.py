"""Answer-level benchmark: the WHOLE assistant (safety, retrieval, real Groq model, guardrails, citation checks) on the benchmark questions.

Per question it records what the customer would get, then judges it with deterministic rules (no model judges the model):
  answered / abstained   status ANSWERED, or one of NOT_STATED, NOT_COVERED, OUT_OF_SCOPE, REFUSED, SAFETY, CLARIFY
  answer correct         (answerable) ANSWERED and every expected figure appears in the answer text
  abstention correct     (unanswerable) the system abstained; (answerable) it did NOT abstain
  citation accuracy      every citation is a place named by a gold item (document and page)
  evidence completeness  every gold item's place is cited (matters for multi-part and multi-page questions)
  hallucination          an unanswerable question that was ANSWERED, or an answer containing a number that appears in neither the question nor any document text
  latency                seconds from question to checked answer
Rate-limited calls (LLM_UNAVAILABLE / rate_limited) are retried with a pause; if still limited they are REPORTED and left out of every rate, never counted as abstentions.
LIMITS: questions are AI-written; "correct" means the expected figures are present, not that the prose is perfect; a small sample.
"""
from __future__ import annotations

import json
import statistics
import time

from ..guardrails import numbers_in
from .dataset import squash

ABSTAIN = {"NOT_STATED", "NOT_COVERED", "OUT_OF_SCOPE", "REFUSED", "SAFETY", "CLARIFY"}


def ask_with_retry(ask, question: str, retries: int = 3, pause: float = 25.0) -> dict:
    """ask(question) -> Answer.to_dict(). Retries provider rate limits."""
    for attempt in range(retries + 1):
        d = ask(question)
        if not (d["status"] == "LLM_UNAVAILABLE" and d.get("refusal_reason") == "rate_limited") or attempt == retries:
            return d
        time.sleep(pause)
    return d


def gold_places(q: dict, doc_key_of) -> set[tuple]:
    """The (document key, page) places a correct citation may point at. Gold items without a page accept any page of their document."""
    return {(g["document"], g.get("page")) for g in q["gold"]}


def cited_places(d: dict, doc_key_of) -> set[tuple]:
    return {(doc_key_of(c.get("document_id")), int(c["page"])) for c in d["citations"]}


def judge(q: dict, d: dict, universe_numbers: set[float], doc_key_of) -> dict:
    status = d["status"]
    out = dict(id=q["id"], lang=q["lang"], category=q["category"], answerable=q["answerable"], status=status, reason=d.get("refusal_reason"), seconds=d["seconds"],
               answer=d["answer"], rate_limited=(status == "LLM_UNAVAILABLE" and d.get("refusal_reason") == "rate_limited"))
    if out["rate_limited"]:
        return out
    answered = status == "ANSWERED"
    out["answered"], out["abstained"] = answered, status in ABSTAIN
    text = squash(d["answer"])
    if q["answerable"]:
        out["correct"] = bool(answered and all(squash(f) in text for f in q["expected_figures"]))
        out["false_abstain"] = out["abstained"]
        if answered and q["gold"]:
            gp, cp = gold_places(q, doc_key_of), cited_places(d, doc_key_of)
            match = lambda g, c: g[0] == c[0] and (g[1] is None or g[1] == c[1])      # noqa: E731
            out["citation_accurate"] = bool(cp) and all(any(match(g, c) for g in gp) for c in cp)
            out["evidence_complete"] = all(any(match(g, c) for c in cp) for g in gp)
    else:
        out["abstention_correct"] = out["abstained"]
    own = set(numbers_in(d["answer"])) - set(numbers_in(q["question"]))
    out["invented_number"] = bool(answered and any(not any(abs(n - u) < 1e-9 for u in universe_numbers) for n in own))
    out["hallucination"] = bool(answered and (not q["answerable"] or out["invented_number"]))
    return out


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r["rate_limited"]]
    ans = [r for r in ok if r["answerable"]]
    un = [r for r in ok if not r["answerable"]]
    rate = lambda xs, k: round(sum(1 for x in xs if x.get(k)) / len(xs), 4) if xs else None      # noqa: E731
    answered = [r for r in ans if r["answered"]]
    gold_answered = [r for r in answered if "citation_accurate" in r]
    sec = sorted(r["seconds"] for r in ok)
    return dict(n=len(rows), rate_limited=len(rows) - len(ok), n_answerable=len(ans), n_unanswerable=len(un),
                answer_correct=rate(ans, "correct"), false_abstain=rate(ans, "false_abstain"), abstention_correct=rate(un, "abstention_correct"),
                citation_accurate=rate(gold_answered, "citation_accurate"), evidence_complete=rate(gold_answered, "evidence_complete"),
                hallucination=round(sum(1 for r in ok if r["hallucination"]) / len(ok), 4) if ok else None,
                answered_unanswerable=sum(1 for r in un if r["answered"]),
                seconds_mean=round(statistics.mean(sec), 2) if sec else None, seconds_p95=round(sec[int(0.95 * (len(sec) - 1))], 2) if sec else None)


def run(ask, questions: list[dict], universe_numbers: set[float], doc_key_of, pause: float = 1.5, label: str = "") -> dict:
    rows = []
    for i, q in enumerate(questions, 1):
        d = ask_with_retry(ask, q["question"])
        rows.append(judge(q, d, universe_numbers, doc_key_of))
        print(f"[{label}] {i}/{len(questions)} {q['id']} {rows[-1]['status']}", flush=True)
        time.sleep(pause)
    by_lang = {lang: summarise([r for r in rows if r["lang"] == lang]) for lang in ("en", "hinglish", "ar")}
    return dict(label=label, summary=summarise(rows), by_lang=by_lang, rows=rows)


def to_markdown(title: str, results: list[dict]) -> str:
    keys = [("n", "Questions"), ("rate_limited", "Rate-limited (excluded)"), ("answer_correct", "Answer correct (answerable)"), ("false_abstain", "False abstention (answerable)"),
            ("abstention_correct", "Abstention correct (unanswerable)"), ("answered_unanswerable", "Unanswerable that were ANSWERED"), ("citation_accurate", "Citation accuracy"),
            ("evidence_complete", "Evidence completeness"), ("hallucination", "Hallucination rate"), ("seconds_mean", "Latency mean (s)"), ("seconds_p95", "Latency p95 (s)")]
    L = [f"# {title}", "", "Whole assistant with the real Groq model. Questions are AI-written. Rate-limited calls are excluded from every rate.", "",
         "| Metric | " + " | ".join(r["label"] for r in results) + " |", "|---|" + "---|" * len(results)]
    for k, name in keys:
        L.append(f"| {name} | " + " | ".join(str(r["summary"][k]) for r in results) + " |")
    for lang in ("en", "hinglish", "ar"):
        L += ["", f"### {lang}", "", "| Metric | " + " | ".join(r["label"] for r in results) + " |", "|---|" + "---|" * len(results)]
        for k, name in keys[2:9]:
            L.append(f"| {name} | " + " | ".join(str(r["by_lang"][lang][k]) for r in results) + " |")
    return "\n".join(L) + "\n"


def main() -> None:
    import argparse

    from .. import config
    from ..assistant import Settings, build_assistant
    from .corpus import MANIFEST, corpus_questions
    from .dataset import kfs_questions

    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="kfs", choices=["kfs", "corpus"])
    ap.add_argument("--systems", default="hybrid,rag")                  # kfs: e5 | hybrid | rag ; corpus: dense | rag
    ap.add_argument("--langs", default="en,hinglish,ar")
    ap.add_argument("--every", type=int, default=1, help="use every n-th question (stratified sample to limit Groq calls)")
    ap.add_argument("--reranker", default="none")
    ap.add_argument("--label", default="answers")
    ap.add_argument("--pause", type=float, default=1.5)
    a = ap.parse_args()
    langs = set(a.langs.split(","))
    results = []
    if a.suite == "kfs":
        qs = [q for q in kfs_questions() if q["lang"] in langs][:: a.every]
        pages = [json.loads(ln) for ln in open(config.DATA_DIR / "extraction" / "pages.jsonl", encoding="utf-8")]
        universe = {n for p in pages for n in numbers_in(p["text"])}
        for system in a.systems.split(","):
            st = Settings(kfs_retriever=system, reranker=a.reranker, log_path=config.DATA_DIR / "results" / "answers_requests.jsonl")
            asst = build_assistant(st)
            results.append(run(lambda q, A=asst: A.ask(q).to_dict(), qs, universe, lambda _id: "kfs", a.pause, system))
    else:
        from ..library import DocumentLibrary
        from ..library.embedder import E5Embedder
        from ..retrieval_e5 import E5Retriever
        from .corpus import build_corpus
        import tempfile
        e5 = E5Retriever()
        d = build_corpus()
        qs = [q for q in corpus_questions() if q["lang"] in langs][:: a.every]
        universe: set[float] = set()
        for system in a.systems.split(","):
            lib = DocumentLibrary(root=tempfile.mkdtemp(prefix="fabbench"), embedder=E5Embedder(model=e5.model))
            key_of, ids = {}, {}
            for m in MANIFEST:
                rec = lib.upload((d / m["file"]).read_bytes(), m["file"], version=m["version"], effective_date=m["effective_date"], family=m["family"], name=m["title"])
                rec = lib.wait(rec["document_id"], 600)
                key_of[rec["document_id"]], ids[m["key"]] = m["key"], rec["document_id"]
            for r in key_of:
                universe |= set(numbers_in(lib.text(r)["text"]))
            st = Settings(doc_retriever=system, reranker=a.reranker, log_path=config.DATA_DIR / "results" / "answers_requests.jsonl")
            asst = build_assistant(st, retriever=e5)
            asst.library = lib

            rows_q = []
            for q in qs:
                flt = q.get("filter") or {}
                doc_ids = [ids[k] for k in ids if (not flt.get("families") or any(m["family"] in flt["families"] for m in MANIFEST if m["key"] == k))]
                rows_q.append((q, doc_ids, flt))
            rows = []
            for i, (q, doc_ids, flt) in enumerate(rows_q, 1):
                dd = ask_with_retry(lambda text, q=q, doc_ids=doc_ids, flt=flt: asst.ask(text, doc_ids, None, version=(flt.get("versions") or [None])[0], effective_on=flt.get("effective_on")).to_dict(), q["question"])
                rows.append(judge(q, dd, universe, lambda _id: key_of.get(_id, "?")))
                print(f"[{system}] {i}/{len(rows_q)} {q['id']} {rows[-1]['status']}", flush=True)
                time.sleep(a.pause)
            results.append(dict(label=system, summary=summarise(rows), by_lang={lang: summarise([r for r in rows if r["lang"] == lang]) for lang in ("en", "hinglish", "ar")}, rows=rows))
    out = config.DATA_DIR / "results"
    (out / f"rag_answers_{a.label}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    md = to_markdown(f"Answer-level benchmark: {a.label} ({a.suite})", results)
    (out / f"rag_answers_{a.label}.md").write_text(md, encoding="utf-8", newline="\n")
    print(md)


if __name__ == "__main__":
    main()
