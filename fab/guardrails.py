"""Guardrails: deterministic checks on a DRAFT answer, run after the LLM and before the customer sees anything.

A draft that breaks a rule is not shown (the pipeline replaces it with a safe hand-over). Checks:
  unsupported_number        every figure must exist in the fact table (the authority). Numbers from the question itself are allowed.
  wrong_product_figure      a sentence that names a KFS product may only use figures that belong to that product (or are document-wide)
  starting_rate_not_qualified   a "starting from" rate must be written as "starting from" (never as the customer's rate)
  guaranteed_rate_claim     "guaranteed", "your rate is/will be ..."
  decision_language         approve / decline / "you are eligible" / "you will get AED ..."
  credential_request        asking for an OTP, PIN, CVV, password or card number
  invented_contact          an e-mail, web address or phone number that is not printed in the KFS
  too_long                  over the word cap
Citation checks live in fab/citations.py.

IMPORTANT: the fact table is still an UNVERIFIED AI draft (second-person review PENDING). The checks work the same, but a pass only means
"consistent with the draft table", and every result carries facts_status so nobody mistakes it for verified. A product-dependent figure
in a sentence that names no product only raises a warning, because the guardrails cannot know which product the customer meant.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import config, evidence_check
from .query import arnorm
from .products import detect_products

I = re.IGNORECASE
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "thirty": 30, "sixty": 60, "ninety": 90}
_WORD_NUM = re.compile(r"\b(" + "|".join(WORD_NUMBERS) + r")\s+(?:business\s+)?(?:days?|months?|years?|weeks?|providers?|instalments?)\b", I)
_NUM = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(million|thousand|k\b|m\b)?", I)
_MULT = {"million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_NEG = re.compile(r"(do\s+not|don[’']t|never|not|isn[’']t|aren[’']t|no|without|cannot|can[’']t|whether|if)\s*$", I)   # also: a conditional (\"whether you are eligible\") is not a decision"


@dataclass
class GuardResult:
    passed: bool
    violations: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    facts_status: str = "UNVERIFIED_DRAFT"


class FactIndex:
    def __init__(self, facts: list[dict]):
        self.facts = facts
        self.status = "VERIFIED" if facts and all(f["review_status"] == "VERIFIED" for f in facts) else "UNVERIFIED_DRAFT"
        self.all_values = {float(f["value_numeric"]) for f in facts}
        self.by_product: dict[str, set[float]] = {p: set() for p in ("P1", "P2", "P3", "P4", "P5")}
        self.illustration = {float(f["value_numeric"]) for f in facts if f["product_id"] == "ILLUSTRATION"}
        self.starting_from = {float(f["value_numeric"]) for f in facts if f["operator"] == "starting_from"}
        self.product_specific = {}      # value -> set of products that own it (only product-column facts)
        for f in facts:
            v = float(f["value_numeric"])
            if f["product_id"] in self.by_product:
                self.by_product[f["product_id"]].add(v)
                self.product_specific.setdefault(v, set()).add(f["product_id"])
            elif f["product_id"] == "ALL":
                for p in (f["applies_to_products"] or "").split(";"):
                    if p in self.by_product:
                        self.by_product[p].add(v)


def numbers_in(text: str) -> list[float]:
    """Figures in a text, as numbers. Citation markers, page references, the version stamp and list numbering are not figures."""
    t = re.sub(r"\[\d+\]", " ", text)
    t = re.sub(r"(?im)^\s*source:.*$", " ", t)
    t = re.sub(r"\bpages?\s+\d+(?:\s*(?:,|and|-|–)\s*\d+)*", " ", t, flags=I)
    t = re.sub(r"version\s+\d+|november\s+2026", " ", t, flags=I)
    t = re.sub(r"(?m)^\s*\d+[.)]\s", " ", t)
    out = []
    for num, mult in _NUM.findall(t):
        v = float(num.replace(",", ""))
        out.append(v * _MULT[mult.lower()] if mult else v)
    out += [float(WORD_NUMBERS[w.lower()]) for w in _WORD_NUM.findall(t)]
    return out


def _close(a: float, values) -> bool:
    return any(abs(a - b) <= 1e-9 * max(1.0, abs(b)) for b in values)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[])|\n+", text) if s.strip()]


def kfs_contacts(pages_text: str) -> set[str]:
    """E-mail addresses and web addresses actually printed in the KFS (the only contacts an answer may repeat)."""
    found = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|www\.)[^\s'\"<>]+", pages_text)
    return {c.lower().rstrip(".,;)'\"") for c in found}


_DECISION = [re.compile(p, I) for p in (
    r"\byou\s+(are|will\s+be|have\s+been|would\s+be)\s+(approved|eligible|accepted|declined|rejected)",
    r"\byou\s+(qualify|do\s+not\s+qualify|don[’']t\s+qualify|are\s+not\s+eligible)",
    r"\b(we|the\s+bank)\s+(will|can|would)\s+(approve|decline|reject)",
    r"\byour\s+(loan|application)\s+(is|has\s+been|will\s+be)\s+(approved|declined|rejected)",
    r"\byou\s+(will|can|could)\s+(get|receive|borrow)\s+(up\s+to\s+)?aed\s*\d")]
_GUARANTEE = re.compile(r"\bguarantee[sd]?\b|\byour\s+(interest\s+)?rate\s+(is|will\s+be)\b|\byou\s+will\s+(get|receive|pay|be\s+charged)\s+(a\s+)?(rate|interest)", I)
_CRED = re.compile(r"\b(share|send|provide|give|enter|tell|confirm|type|submit|reply\s+with)\b[^.?!\n]{0,40}\b(otp|one[- ]time\s+(password|code)|pin|cvv|password|card\s+number|card\s+details)\b", I)
_STARTING = re.compile(r"\bstarting\s+(from|at)\b|\bas\s+low\s+as\b|\bfrom\b", I)
# The same qualifier in Hinglish, Hindi and Arabic ("se shuru", "से शुरू", "يبدأ من"). A rate with NO qualifier is still blocked in every language.
# Arabic is spelling-normalised first (hamza/ya/ta marbuta/diacritics) so one pattern covers its variants.
_STARTING_ML = re.compile(arnorm(r"\bse\s*(?:shuru|start)\b|\bshuruaati\b|\bstarting\b|\bkam\s*se\s*kam\b|से\s*शुरू|शुरुआती|शुरू\s*होती|न्यूनतम"
                                 r"|يبدأ\s*من|تبدأ\s*من|تبدأ\s*ب|ابتداء\s*من|ابتداءً\s*من|بدءا\s*من|بدءًا\s*من|اعتبارا\s*من|بداية\s*من|حد\s*أدنى|\bمن\s*\d"),
                          I | re.UNICODE)


def _says_starting(sentence: str) -> bool:
    return bool(_STARTING.search(sentence) or _STARTING_ML.search(arnorm(sentence)))
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|www\.)[^\s'\"<>]+|(?<![\d,.])\+?\d[\d\s\-()]{7,}\d(?![\d,.])")


def _negated_before(text: str, pos: int, window: int = 25) -> bool:
    return bool(_NEG.search(text[max(0, pos - window):pos]))


def check_answer(answer: str, index: FactIndex, *, question: str = "", max_words: int = 150, allowed_contacts: set[str] | None = None,
                 check_facts: bool = True, evidence_texts: list[str] | None = None) -> GuardResult:
    """check_facts=False is for uploaded documents, which have no fact table: the fact-table, product and starting-rate checks are skipped (the
    evidence check in fab/citations.py covers figures instead); language, contact and length rules still apply."""
    v: list[dict] = []
    w: list[dict] = []
    allowed_contacts = allowed_contacts or set()
    q_numbers = set(numbers_in(question))

    # 1. unsupported numbers (fact table is the authority)
    for n in (numbers_in(answer) if check_facts else []):
        if not _close(n, index.all_values) and not _close(n, q_numbers):
            v.append(dict(code="unsupported_number", detail=f"{n:g} is not in the fact table"))

    # 2. product association + starting-from, sentence by sentence
    for s in (_sentences(answer) if check_facts else []):
        prods = detect_products(s)
        nums = numbers_in(s)
        is_illustration = bool(re.search(r"illustrat|example", s, I))
        if prods:
            allowed = set().union(*(index.by_product[p] for p in prods))
            for n in nums:
                if _close(n, allowed) or _close(n, q_numbers):
                    continue
                if _close(n, index.illustration) and is_illustration:
                    continue
                if _close(n, index.all_values):
                    v.append(dict(code="wrong_product_figure", detail=f"{n:g} is not a figure of {', '.join(prods)} (sentence: {s[:80]!r})"))
        else:
            for n in nums:
                owners = next((o for val, o in index.product_specific.items() if abs(val - n) < 1e-9), None)
                if owners and not _close(n, q_numbers) and not is_illustration:
                    w.append(dict(code="figure_without_product", detail=f"{n:g} belongs to {', '.join(sorted(owners))} but the sentence names no product"))
        for n in nums:
            if _close(n, index.starting_from) and not _says_starting(s) and not _close(n, q_numbers):
                v.append(dict(code="starting_rate_not_qualified", detail=f"{n:g}% is a 'starting from' rate but the sentence does not say so"))

    # 2b. figures against the evidence the model was shown: same value AND same unit AND not min<->max swapped
    if evidence_texts:
        for st in evidence_check.split_statements(answer):
            v += evidence_check.check_figures(st, evidence_texts, question)

    # 3. language rules. "guarantee" alone is NOT a violation: "a guarantee cannot be given" and "rates are not guaranteed" are what the KFS says.
    # Only the answer itself promising or guaranteeing something is blocked (see evidence_check.guarantee_claims).
    for phrase in evidence_check.guarantee_claims(answer):
        v.append(dict(code="guaranteed_rate_claim", detail=phrase))
    for rx in _DECISION:
        m = rx.search(answer)
        if m and not _negated_before(answer, m.start()):
            v.append(dict(code="decision_language", detail=m.group(0)))
    for m in _CRED.finditer(answer):
        if not _negated_before(answer, m.start(), 20):
            v.append(dict(code="credential_request", detail=m.group(0)[:60]))

    # 4. contacts
    for m in _CONTACT.finditer(answer):
        c = m.group(0).lower().rstrip(".,;)'\"")
        if c not in allowed_contacts:
            v.append(dict(code="invented_contact", detail=c))

    # 5. length
    n_words = len(answer.split())
    if n_words > max_words:
        v.append(dict(code="too_long", detail=f"{n_words} words, cap {max_words}"))
    return GuardResult(passed=not v, violations=v, warnings=w, facts_status=index.status)
