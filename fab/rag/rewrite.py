"""Controlled query rewriting (ADR-0003). Deterministic, no model call, at most three search queries, invariants checked in code.

Variants: the ORIGINAL question (always searched, always the only text the reranker and the answer model see), the NORMALISED question (ASCII digits, Unicode and
Arabic spelling variants, repeated-letter typos), and the CANONICAL TERMS query (English KFS concept terms from fab/query.py, for example "instalment late payment
fee" for "late fee kitni hai"). A variant is used only if it passes the invariants for its kind:
  numbers     every number of the question appears in the variant            (required for the normalised variant)
  negation    every negation word of the question is still there             (required for the normalised variant)
  products    every product named in the question is still named             (required for the normalised variant)
The canonical-terms query is a supplement for exact-word search; it intentionally drops numbers and filler words, so it is used for BM25 only and is
marked `negated=True` when the question contains a negation (the reranker and the answer model always see the original, so a negation is never lost).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..products import detect_products
from ..query import normalise, understand

_NEG_WORDS = frozenset("not no never without cannot can't cant don't dont doesn't doesnt isn't isnt aren't arent won't wont neither nor nahi nahin na bina mat "
                       "नहीं बिना मत لا لم لن ليس بدون غير".split())
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(normalise(text))}


def negations(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]+(?:'[a-z]+)?", normalise(text)) if w in _NEG_WORDS}


@dataclass
class Variant:
    kind: str                 # original | normalised | terms
    text: str
    used: bool = True
    problems: list[str] = field(default_factory=list)


@dataclass
class Rewrites:
    original: str
    lang: str
    variants: list[Variant]
    concepts: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    negated: bool = False

    def used(self, *kinds: str) -> list[str]:
        return [v.text for v in self.variants if v.used and (not kinds or v.kind in kinds)]

    def terms(self) -> str:
        t = [v.text for v in self.variants if v.used and v.kind == "terms"]
        return t[0] if t else ""

    def trace(self) -> dict:
        return dict(lang=self.lang, negated=self.negated, concepts=self.concepts, variants=[dict(kind=v.kind, text=v.text, used=v.used, problems=v.problems) for v in self.variants])


def check_invariants(original: str, variant: str, kind: str) -> list[str]:
    problems = []
    if kind == "normalised":
        if numbers(original) - numbers(variant):
            problems.append("number_lost")
        if negations(original) - negations(variant):
            problems.append("negation_lost")
        if set(detect_products(original)) - set(detect_products(variant)):
            problems.append("product_lost")
    return problems


def rewrite(question: str, enabled: bool = True) -> Rewrites:
    u = understand(question)
    variants = [Variant("original", question)]
    neg = bool(negations(question))
    if enabled:
        if u.normalised and u.normalised != question:
            v = Variant("normalised", u.normalised, problems=check_invariants(question, u.normalised, "normalised"))
            v.used = not v.problems
            variants.append(v)
        terms = "; ".join(u.concepts)
        if terms:
            variants.append(Variant("terms", terms))
    return Rewrites(question, u.lang, variants, list(u.concepts), list(u.products), neg)
