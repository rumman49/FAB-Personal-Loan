"""Benchmark Stage C: retrieval methods on the four carried-forward chunkers. All local. No LLM.

Chunkers (owner-approved carry-forward; no final winner is declared):
  C1 product cell -> whole row (hierarchical: find the cell, return its row)   C2 product cell
  C3 table row                                                               C4 fixed 120 words
Retrievers:
  bm25-orig        the existing tokenizer, unchanged (Stage B)
  bm25-light       a lighter stemmer that makes reschedule/rescheduling and cancel/cancellation match (fab/stage_c.py), tool synonyms kept
  bm25-light-nosyn same, without the tool's built-in synonym table (it was written for a risk-policy library, not for this document)
  dense-e5         intfloat/multilingual-e5-base
  dense-mpnet      paraphrase-multilingual-mpnet-base-v2
  hybrid-*         reciprocal-rank fusion (k=60) of the chosen BM25 variant and each dense model
  nomic-embed-text: DROPPED by the owner on 2026-11-25 (it needed Ollama); never run

Scoring is figure-level (see fab/stage_b.py). A returned chunk is RELEVANT when it contains the exact source text of one of the question's
evidence facts (and, for product-tagged chunks, sits under that fact's own product column).
Hit@K = some relevant chunk in the top K. Recall@K = share of the question's evidence facts held by the top K chunks.
Precision@K = share of the top K chunks that are relevant. MRR = 1 / rank of the first relevant chunk (top 10). nDCG@K = binary gains.
Own-column accuracy@1 = of the questions whose top-1 *retrieved unit* holds an evidence fact's text, the share where it is also under that
fact's own product column. It is only defined for product-tagged units (cells) and is a stand-in for "product association accuracy", because the
mapping from the dataset's two product labels to the five KFS columns is PENDING.

PRELIMINARY: the evidence facts and labels are AI-written and UNVERIFIED. The questions are built from templates, so the real number of
independent questions is far smaller than 2,799; differences of a few points are not meaningful. Numerical-fact accuracy against VERIFIED facts: NOT TESTED.
No setting was tuned on the questions except one disclosed choice: which BM25 variant feeds the hybrid (picked by mean MRR over the four chunkers).

Run:  python -m fab.stage_c    (writes data/results/stage_C.json and stage_C.md; takes several minutes on CPU)
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from ctypes import wintypes

os.environ.setdefault("HF_HUB_OFFLINE", "1")          # everything local: the models were downloaded earlier by fab.models

import numpy as np  # noqa: E402

from . import config, stage_b as sb  # noqa: E402
from .facts import build_rows  # noqa: E402
from .models import MODELS  # noqa: E402

sys.path.insert(0, str(config.ROOT / "tools"))
import common  # noqa: E402

KS = (1, 3, 5)
TOP = 10
RRF_K = 60
CACHE = config.DATA_DIR / "cache"


# ------------------------------------------------------------------ tokenizer variants
_WORD = re.compile(r"[a-z0-9]+(?:[.\-_][a-z0-9]+)*")


def light_stem(t: str) -> str:
    """Strip common endings so reschedule/rescheduling and cancel/cancellation meet. Applied to documents and questions alike.
    Written from general English suffix rules, not from the question labels."""
    if len(t) <= 3 or t.isdigit():
        return t
    for suf in ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "s", "e"):
        if t.endswith(suf) and len(t) - len(suf) >= (3 if suf == "s" and not t.endswith("ss") else 4):
            t = t[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
            break
    if len(t) > 4 and t[-1] == t[-2] and t[-1] in "lsz":      # cancell -> cancel
        t = t[:-1]
    return t


def light_tokens(text: str) -> list[str]:
    out = []
    for m in _WORD.findall(text.lower()):
        for p in [m] + (re.split(r"[.\-_]", m) if re.search(r"[.\-_]", m) else []):
            if p and p not in common.STOP and not (p.isdigit() and len(p) == 1):
                out.append(light_stem(p))
    return out


@contextmanager
def tokenizer(variant: str):
    orig_tokens, orig_syn = common.tokens, dict(common.SYN)
    if variant != "orig":
        common.tokens = light_tokens
    if variant == "light-nosyn":
        common.SYN.clear()
    try:
        yield
    finally:
        common.tokens = orig_tokens
        common.SYN.clear()
        common.SYN.update(orig_syn)


# ------------------------------------------------------------------ chunk sets
def make_setups(pages, rows):
    cells = sb.chunk_cell(pages, rows)
    parents = sb.parents_for_cells(pages, rows)
    pkeys = list(parents)
    hier_returned = [dict(parents[k], id=k) for k in pkeys]
    hier_map = [pkeys.index(c["parent"]) for c in cells]
    row = sb.chunk_row(pages, rows)
    fixed = sb.chunk_fixed(120)(pages, rows)
    setups = [
        dict(name="C1 product cell -> whole row", units=cells, returned=hier_returned, u2r=hier_map),
        dict(name="C2 product cell", units=cells, returned=cells, u2r=list(range(len(cells)))),
        dict(name="C3 table row", units=row, returned=row, u2r=list(range(len(row)))),
        dict(name="C4 fixed 120 words", units=fixed, returned=fixed, u2r=list(range(len(fixed)))),
    ]
    for s in setups:
        for i, u in enumerate(s["units"]):
            u["_i"] = i
    return setups


def coverage_matrices(chunks, facts):
    """text-only and product-checked coverage, (n_chunks x n_facts) booleans."""
    sq = [squash_cache(c["text"]) for c in chunks]
    ct = np.array([[f["_sq"] in s for f in facts] for s in sq])
    cp = np.array([[ct[i, j] and sb.covers(c, f) for j, f in enumerate(facts)] for i, c in enumerate(chunks)])
    return ct, cp


_SQ: dict[str, str] = {}


def squash_cache(t):
    if t not in _SQ:
        _SQ[t] = sb.squash(t)
    return _SQ[t]


# ------------------------------------------------------------------ rankers (each returns, per question, unit indexes best-first)
def bm25_rank(setup, questions, variant):
    with tokenizer(variant):
        bm = common.BM25(setup["units"])
        t0 = time.perf_counter()
        ranks = [[h["_i"] for h in bm.search(q["question"], 50)] for q in questions]
        ms = (time.perf_counter() - t0) / len(questions) * 1000
    return ranks, ms


def rrf(lists, k=RRF_K):
    score = {}
    for lst in lists:
        for r, i in enumerate(lst, 1):
            score[i] = score.get(i, 0.0) + 1.0 / (k + r)
    return [i for i, _ in sorted(score.items(), key=lambda t: (-t[1], t[0]))]


def peak_mb():
    try:
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        return round(pmc.PeakWorkingSetSize / 1e6)
    except Exception:
        return None


class Dense:
    def __init__(self, key):
        from sentence_transformers import SentenceTransformer
        m = MODELS[key]
        self.key, self.cfg = key, m
        t0 = time.perf_counter()
        self.model = SentenceTransformer(m["repo"], device="cpu")
        self.load_s = round(time.perf_counter() - t0, 1)
        self.peak_after_load_mb = peak_mb()

    def enc(self, texts, prefix):
        return self.model.encode([prefix + t for t in texts], batch_size=32, normalize_embeddings=True, show_progress_bar=False)

    def query_matrix(self, questions):
        texts = [q["question"] for q in questions]
        h = hashlib.sha256((self.cfg["repo"] + "|" + self.cfg["query_prefix"] + "|".join(texts)).encode()).hexdigest()[:16]
        path = CACHE / f"q_{self.key}_{h}.npy"
        if path.exists():
            return np.load(path), None
        t0 = time.perf_counter()
        m = self.enc(texts, self.cfg["query_prefix"])
        sec = time.perf_counter() - t0
        CACHE.mkdir(parents=True, exist_ok=True)
        np.save(path, m)
        return m, sec

    def single_query_ms(self, questions, n=30):
        ts = []
        for q in questions[:n]:
            t0 = time.perf_counter()
            self.enc([q["question"]], self.cfg["query_prefix"])
            ts.append((time.perf_counter() - t0) * 1000)
        return round(float(np.median(ts)), 1)


# ------------------------------------------------------------------ metrics
def to_returned(unit_rank, u2r, n=TOP):
    out, seen = [], set()
    for u in unit_rank:
        r = u2r[u]
        if r not in seen:
            seen.add(r)
            out.append(r)
            if len(out) == n:
                break
    return out


def metrics(returned_ranks, qs_facts, cp, ret_chars, unit_ranks, ut, up, tagged):
    n = len(qs_facts)
    hit = {k: 0 for k in KS}; rec = {k: 0.0 for k in KS}; prec = {k: 0.0 for k in KS}; ndcg = {k: 0.0 for k in KS}
    mrr = 0.0; ctx3 = 0.0; text_hit1 = prod_hit1 = 0
    disc = 1.0 / np.log2(np.arange(2, TOP + 2))
    for rk, ev, ur in zip(returned_ranks, qs_facts, unit_ranks):
        sub = cp[:, ev]                                   # chunks x evidence facts
        rel = sub.any(axis=1)
        for k in KS:
            top = rk[:k]
            hit[k] += bool(rel[top].any())
            rec[k] += sub[top].any(axis=0).mean() if top else 0.0
            prec[k] += rel[top].sum() / k
            gains = rel[rk[:k]].astype(float)
            dcg = float((gains * disc[:len(gains)]).sum())
            ideal = min(k, int(rel.sum()))
            ndcg[k] += dcg / float(disc[:ideal].sum()) if ideal else 0.0
        first = next((r for r, c in enumerate(rk, 1) if rel[c]), None)
        mrr += 1.0 / first if first else 0.0
        ctx3 += sum(ret_chars[c] for c in rk[:3])
        if tagged and ur:
            if ut[ur[0]][ev].any():
                text_hit1 += 1
                prod_hit1 += bool(up[ur[0]][ev].any())
    out = {f"hit@{k}": round(hit[k] / n, 4) for k in KS}
    out |= {f"recall@{k}": round(rec[k] / n, 4) for k in KS} | {f"precision@{k}": round(prec[k] / n, 4) for k in KS}
    out |= {f"ndcg@{k}": round(ndcg[k] / n, 4) for k in KS} | {"mrr": round(mrr / n, 4), "ctx_chars@3": round(ctx3 / n)}
    out["own_column_acc@1"] = round(prod_hit1 / text_hit1, 4) if tagged and text_hit1 else None
    return out


def breakdown(returned_ranks, questions, qs_idx, cp, qs_facts, key):
    from collections import defaultdict
    d = defaultdict(lambda: [0, 0])
    for rk, ev, qi in zip(returned_ranks, qs_facts, qs_idx):
        h = bool(cp[:, ev].any(axis=1)[rk[:3]].any())
        g = questions[qi][key]
        d[g][0] += h; d[g][1] += 1
    return {g: round(a / b, 3) for g, (a, b) in sorted(d.items())}


# ------------------------------------------------------------------ the run
def run() -> dict:
    config.verify_pdf()
    pages, rows = sb.load()
    facts = build_rows()
    for f in facts:
        f["_sq"] = sb.squash(f["source_text"])
    fid = {f["fact_id"]: i for i, f in enumerate(facts)}
    questions = sb.load_questions()
    qs_idx = [i for i, q in enumerate(questions) if q["facts"]]
    scored = [questions[i] for i in qs_idx]
    qs_facts = [[fid[x] for x in q["facts"]] for q in scored]
    setups = make_setups(pages, rows)

    dense = {}
    model_info = {}
    for key in MODELS:
        d = Dense(key)
        qm, sec = d.query_matrix(scored)
        d.qmat = qm
        dense[key] = d
        model_info[key] = dict(repo=d.cfg["repo"], query_prefix=d.cfg["query_prefix"], passage_prefix=d.cfg["passage_prefix"],
                               load_s=d.load_s, peak_rss_mb_after_load=d.peak_after_load_mb,
                               batch_query_encode_ms_per_query=round(sec / len(scored) * 1000, 1) if sec else "cached (not re-timed)",
                               single_query_encode_ms_median=d.single_query_ms(scored))

    results = []
    per_setup = {}
    for s in setups:
        ut, up = coverage_matrices(s["units"], facts)
        rt, rp = coverage_matrices(s["returned"], facts)
        chars = [len(c["text"]) for c in s["returned"]]
        tagged = any(u.get("products") for u in s["units"])
        per_setup[s["name"]] = (s, ut, up, rt, rp, chars, tagged)

    def add(sname, rname, unit_ranks, ms_extra, extra=None):
        s, ut, up, rt, rp, chars, tagged = per_setup[sname]
        ret = [to_returned(r, s["u2r"]) for r in unit_ranks]
        m = metrics(ret, qs_facts, rp, chars, unit_ranks, ut, up, tagged)
        row = dict(chunker=sname, retriever=rname, n_chunks=len(s["returned"]), n_units=len(s["units"]), **m,
                   ms_per_query=round(ms_extra, 2) if ms_extra is not None else None,
                   hit3_by_intent=breakdown(ret, questions, qs_idx, rp, qs_facts, "intent"),
                   hit3_by_style=breakdown(ret, questions, qs_idx, rp, qs_facts, "style"), **(extra or {}))
        results.append(row)
        return unit_ranks

    bm_ranks = {}
    for s in setups:
        for v in ("orig", "light", "light-nosyn"):
            r, ms = bm25_rank(s, scored, v)
            bm_ranks[(s["name"], v)] = r
            add(s["name"], f"bm25-{v}", r, ms)
    # disclosed choice: the BM25 variant that feeds the hybrid = best mean MRR over the four chunkers
    mean_mrr = {v: np.mean([x["mrr"] for x in results if x["retriever"] == f"bm25-{v}"]) for v in ("orig", "light", "light-nosyn")}
    best_bm = max(mean_mrr, key=mean_mrr.get)

    for key, d in dense.items():
        for s in setups:
            t0 = time.perf_counter()
            dm = d.enc([u["text"] for u in s["units"]], d.cfg["passage_prefix"])
            doc_s = time.perf_counter() - t0
            t1 = time.perf_counter()
            sims = d.qmat @ dm.T
            order = np.argsort(-sims, axis=1)[:, :50]
            search_ms = (time.perf_counter() - t1) / len(scored) * 1000
            dr = [list(map(int, o)) for o in order]
            enc_ms = model_info[key]["single_query_encode_ms_median"]
            add(s["name"], f"dense-{key}", dr, search_ms + enc_ms, dict(doc_encode_s=round(doc_s, 2)))
            hy = [rrf([b, x]) for b, x in zip(bm_ranks[(s["name"], best_bm)], dr)]
            add(s["name"], f"hybrid-{key}+bm25-{best_bm}", hy, search_ms + enc_ms + 0.5)

    model_info["_run"] = dict(peak_rss_mb_end=peak_mb(), python=sys.version.split()[0], numpy=np.__version__, cpu_threads=None)
    try:
        import sentence_transformers, torch, transformers
        model_info["_run"] |= dict(torch=torch.__version__, sentence_transformers=sentence_transformers.__version__,
                                   transformers=transformers.__version__, cpu_threads=torch.get_num_threads())
    except Exception:
        pass
    revs = config.DATA_DIR / "results" / "models.json"
    if revs.exists():
        mj = json.loads(revs.read_text(encoding="utf-8"))
        for k in MODELS:
            model_info[k]["revision"] = mj[k]["revision"]; model_info[k]["disk_mb"] = mj[k]["size_mb"]
    return dict(stage="C", status="PRELIMINARY: AI-written, UNVERIFIED labels; templated questions", questions=len(questions),
                scored_questions=len(scored), n_facts=len(facts), hybrid_bm25_variant=best_bm, mean_mrr_bm25_variants={k: round(float(v), 4) for k, v in mean_mrr.items()},
                results=results, models=model_info,
                blocked="nomic-embed-text baseline: dropped by the owner (2026-11-25); never run",
                not_tested="numerical-fact accuracy against VERIFIED facts (none exist yet); product association against the dataset's two product labels (mapping PENDING)")


def to_markdown(res) -> str:
    L = [f"# Stage C: retrieval methods ({res['scored_questions']} scored questions, {res['n_facts']} facts)", "",
         f"**{res['status']}.** Not independent evidence: the evidence facts were chosen by the same AI that wrote the questions' labels, and wording templates repeat.",
         "Do not treat differences of a few points as real. No final retrieval or chunking winner is declared here.", "",
         f"Hybrid used the BM25 variant `{res['hybrid_bm25_variant']}` (best mean MRR of the three: {res['mean_mrr_bm25_variants']}).", ""]
    for ch in dict.fromkeys(r["chunker"] for r in res["results"]):
        L += [f"## {ch}", "", "| Retriever | Hit@1 | Hit@3 | Hit@5 | Recall@5 | Prec@3 | MRR | nDCG@5 | Own-col@1 | ctx chars@3 | ms/query |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in (x for x in res["results"] if x["chunker"] == ch):
            oc = "n/a" if r["own_column_acc@1"] is None else f"{r['own_column_acc@1']:.0%}"
            L.append(f"| {r['retriever']} | {r['hit@1']:.1%} | {r['hit@3']:.1%} | {r['hit@5']:.1%} | {r['recall@5']:.1%} | {r['precision@3']:.1%} | {r['mrr']:.3f} | {r['ndcg@5']:.3f} | {oc} | {r['ctx_chars@3']} | {r['ms_per_query']} |")
        L.append("")
    L += ["## Models and resources (this machine: Intel Core 7 150U, 15.7 GB RAM, CPU only)", "", "| Model | Revision | Disk | Load | Encode 1 query (median) | Peak RAM after load |", "|---|---|---|---|---|---|"]
    for k, m in res["models"].items():
        if k.startswith("_"):
            continue
        L.append(f"| {m['repo']} | {m.get('revision', '')[:10]} | {m.get('disk_mb', '?')} MB | {m['load_s']} s | {m['single_query_encode_ms_median']} ms | {m['peak_rss_mb_after_load']} MB |")
    L += ["", f"Run: {res['models']['_run']}", "", f"Blocked: {res['blocked']}.", f"Not tested: {res['not_tested']}."]
    return "\n".join(L) + "\n"


def main() -> None:
    res = run()
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "stage_C.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    md = to_markdown(res)
    (out / "stage_C.md").write_text(md, encoding="utf-8", newline="\n")
    config.verify_pdf()
    print(md)


if __name__ == "__main__":
    main()
