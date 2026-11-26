"""BM25 (Okapi) over child chunks with an inverted index and a candidate mask. No dependency.

Tokens: text is normalised first (ASCII digits, Unicode NFKC, lower case, Arabic spelling variants unified; the same normalisation the query side uses) and
split into letter/digit runs. English words get a light stemmer; Arabic and Devanagari words are kept as they are. Figures stay whole ("1.05" is split by the
word pattern into "1" and "05", so figures are ALSO added as one token to keep "1.05%" findable).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

import numpy as np

from ..query import normalise

_WORD = re.compile(r"[^\W_]+(?:[.,][0-9]+)*", re.UNICODE)
_STOP = frozenset("a an the and or of to in on for with by at from as is are was were be been it its this that these those what which who how do does did can could should "
                  "would may might my your i me we you they any all each per about into if then than so not no yes will shall also only more most less".split())


def light_stem(t: str) -> str:
    if len(t) <= 3 or not t.isascii() or t.isdigit():
        return t
    for suf in ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "s", "e"):
        if t.endswith(suf) and len(t) - len(suf) >= (3 if suf == "s" and not t.endswith("ss") else 4):
            t = t[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
            break
    return t


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for w in _WORD.findall(normalise(text)):
        w = w.replace(",", "")
        if w in _STOP:
            continue
        out.append(light_stem(w))
        if "." in w:                                  # "1.05" -> also "1" and "05" so partial matches still count
            out += [p for p in w.split(".") if p]
    return out


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.4, b: float = 0.75):
        self.k1, self.b = k1, b
        self.n = len(docs)
        self.len = np.zeros(self.n, dtype="float32")
        self.post: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, d in enumerate(docs):
            tf = Counter(tokens(d))
            self.len[i] = sum(tf.values())
            for t, f in tf.items():
                self.post[t].append((i, f))
        self.avg = float(self.len.mean()) if self.n else 0.0
        self.idf = {t: math.log(1 + (self.n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.post.items()}

    def scores(self, query: str, mask: np.ndarray | None = None) -> np.ndarray:
        s = np.zeros(self.n, dtype="float32")
        for t in dict.fromkeys(tokens(query)):
            p = self.post.get(t)
            if not p:
                continue
            idf = self.idf[t]
            for i, f in p:
                s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        if mask is not None:
            s = np.where(mask, s, 0.0)
        return s
