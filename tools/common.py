"""Shared helpers for the local risk assistant: paths, tokenizer, synonyms, BM25 search.
No third-party packages needed (PyYAML only where noted in other scripts)."""
import collections
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QB = os.path.dirname(HERE)                                 # Risk Question Bank/ (only used by golden_select.py)

def _find_rb():
    """Risk-Banking folder: env RISK_BANKING, else walk up from here (works on the Mac and in a repo copy on Windows)."""
    if os.environ.get("RISK_BANKING"): return os.path.abspath(os.environ["RISK_BANKING"])
    d = HERE
    for _ in range(6):
        if os.path.isdir(os.path.join(d, "risk-platform")) and os.path.isdir(os.path.join(d, "credit-policy-uae")): return d
        if os.path.isdir(os.path.join(d, "Risk-Banking")): return os.path.join(d, "Risk-Banking")
        d = os.path.dirname(d)
    return None   # FIX (bug 2): was SystemExit at import time, which broke even scripts that only read the index

RB = _find_rb()                                            # None when the old folder is not there; only build_index.py needs it
RM = os.path.dirname(RB) if RB else None                   # paths are cited as Risk-Banking/...
INDEX_DIR = os.environ.get("FAB_INDEX_DIR") or os.path.join(HERE, "index")   # FIX: one place for the index folder (tests can redirect it)
LOG_DIR = os.environ.get("FAB_LOG_DIR") or os.path.join(HERE, "logs")
INDEX = os.path.join(INDEX_DIR, "chunks.jsonl")


def require_rb():
    """Only the index builder needs the old source folder; stop with a clear message there, not at import."""
    if RB is None or not os.path.isdir(RB):
        raise SystemExit("build_index.py reads the old Risk-Banking source folder, which was not found. Set RISK_BANKING to it.")
    return RB


def utf8_console():
    """FIX: Windows consoles use cp1252 and crash on characters such as the bullet in the FAB PDF."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

STOP = set("""a an the and or of to in on for with by at from as is are was were be been being it its this that these
those what which who whom whose when where why how do does did can could should would may might must shall will
our your their his her we you they i me my any all each every if then than so not no yes into about under over
between per via there here has have had also only more most less least such same other another one two use used""".split())

# query-side expansion: term -> extra terms (weighted 0.5)
SYN = {
    "dbr": "debt burden ratio", "debt": "dbr", "burden": "dbr",
    "aecb": "bureau etihad credit score", "bureau": "aecb", "3i": "aecb score",
    "ltv": "loan value", "dpd": "days past due arrears", "arrears": "dpd overdue",
    "eosb": "end service gratuity", "gratuity": "eosb eos", "stl": "salary transfer assigned",
    "kfs": "key facts statement", "cbuae": "central bank regulator", "regulator": "cbuae",
    "pd": "probability default", "default": "pd", "ecl": "expected credit loss provision",
    "provision": "ecl ifrs", "loan": "finance", "finance": "loan", "mortgage": "home finance",
    "home": "mortgage", "card": "cards credit", "auto": "vehicle car", "car": "auto vehicle",
    "refer": "referral refer", "decline": "knockout reject", "knockout": "decline",
    "fee": "fees charge", "early": "settlement", "settlement": "early ibra",
    "complaint": "complaints sanadak", "fraud": "fraud identity", "murabaha": "tawarruq islamic",
    "takaful": "insurance cover", "expat": "expatriate non national", "national": "uae nationals emirati",
    "retiree": "pension retired", "self": "employed business trade licence",
}

def stem(t):
    if len(t) > 4 and t.endswith("ies"): return t[:-3] + "y"
    if len(t) > 5 and t.endswith("ing"): return t[:-3]
    if len(t) > 4 and t.endswith("ed") and not t.endswith("eed"): return t[:-2]
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"): return t[:-1]
    return t

def tokens(text):
    out = []
    for m in re.findall(r"[a-z0-9]+(?:[.\-_][a-z0-9]+)*", text.lower()):
        parts = [m] + (re.split(r"[.\-_]", m) if re.search(r"[.\-_]", m) else [])
        for p in parts:
            if p and p not in STOP and not (p.isdigit() and len(p) == 1):
                out.append(stem(p))
    return out

def load_chunks():
    with open(INDEX, encoding="utf-8") as fh:
        return [json.loads(ln) for ln in fh]

class BM25:
    def __init__(self, chunks, k1=1.4, b=0.75):
        self.chunks = chunks; self.k1 = k1; self.b = b
        self.tf = [collections.Counter(tokens(c["heading"] + " " + c["heading"] + " " + c["text"])) for c in chunks]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = collections.Counter()
        for t in self.tf: df.update(t.keys())
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
        self.post = collections.defaultdict(list)
        for i, t in enumerate(self.tf):
            for w in t: self.post[w].append(i)

    def query_terms(self, q):
        base = collections.Counter(tokens(q))
        terms = {w: 1.0 for w in base}
        for w in list(base):
            for x in tokens(SYN.get(w, "")):
                terms.setdefault(x, 0.5)
        return terms

    def search(self, q, k=5):
        terms = self.query_terms(q)
        score = collections.defaultdict(float); hits = collections.defaultdict(set)
        for w, wt in terms.items():
            idf = self.idf.get(w)
            if not idf: continue
            for i in self.post[w]:
                f = self.tf[i][w]
                score[i] += wt * idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
                if wt == 1.0: hits[i].add(w)
        ranked = sorted(score, key=score.get, reverse=True)[:k]
        # coverage: share of the query's informative words (idf weight) found in the chunk
        # a word that appears in no source counts at full weight and is never "found": a strong out-of-scope sign
        top = max(self.idf.values()) if self.idf else 1
        info = {w: self.idf.get(w, top) for w, wt in terms.items() if wt == 1.0}
        tot = sum(info.values()) or 1
        return [dict(self.chunks[i], score=round(score[i], 2),
                     coverage=round(sum(info[w] for w in hits[i]) / tot, 2)) for i in ranked]

def cite(c):
    return f'{c["path"]}:{c["line_start"]}-{c["line_end"]}'
