"""Answer in the customer's language. Three small wrappers around the existing pipeline; the pipeline itself is not changed.

  LanguageLLM     appends a language rule to the system prompt (reply in the customer's language; keep figures, AED, product names and [1] markers as they
                  are), turns Hindi/Arabic digits into 0-9 BEFORE any check sees the reply, and turns a "this is not stated" reply written in the customer's
                  language into the canonical English "not stated" sentence the pipeline understands. English questions pass through untouched.
  LanguageRouter  the intent/answer-kind classifier was trained on English only; for a non-English question it is ignored (no guess).
  localize        after the pipeline, replaces the assistant's own fixed texts (refusals, hand-overs, notices) by their translation (fab/messages.py).
                  The answer model's own sentences are never rewritten. A sponsor-approved safety text is never translated.

Every figure check, citation check and guardrail still runs on the reply exactly as before, on ASCII digits. Language only changes wording.
"""
from __future__ import annotations

import re

from .language import FORCE_LANG, answer_matches, describe, detect, digits_to_ascii
from . import safety
from .messages import t
from .pipeline import Answer, Route
from .products import detect_products

_QUESTION = re.compile(r"Question:\s*(.*?)\n\s*\n\s*Evidence:", re.S)
_NOT_STATED_TOKEN = re.compile(r"^\s*\[NOT_STATED\]", re.I)
_NOT_STATED_WORDS = re.compile(r"nahi\s+(bataya|likha|diya|mention|mila)|mention\s+nahi|\bnot\s+stated\b|उल्लेख\s+नहीं|नहीं\s+(बताया|लिखा|दिया|मिला)|لم\s+يرد|غير\s+مذكور", re.I)
_MARKER = re.compile(r"\[\d+\]")

_RULE_ANY = ("If the customer wrote in a language other than English, reply in that language. Reply in the SAME SCRIPT as the question: a question written in Roman "
            "(English) letters is answered in Roman letters, never in Devanagari or Arabic script.")
_RULE_NON_EN = (
    "LANGUAGE: the customer wrote in {lang}. Write your whole reply in that language (and script), not in English. {script}"
    "Keep exactly as they appear in the evidence: figures written as digits (never convert them to lakh, crore or words), AED, product names, "
    "document terms and the evidence markers like [1]. Rewrite sentences from the evidence in the customer's language; do not paste English sentences. {example}"
    "If the evidence does not answer the question, reply with ONLY the token [NOT_STATED] and nothing else."
)
_SCRIPT = {"hinglish": "Use ONLY Roman (English) letters, exactly as the customer did; do NOT use Devanagari script. ", "hi": "Use Devanagari script. ", "ar": "Use Arabic script. "}
# Shape only, with placeholders: real figures here could be copied into answers by mistake.
_EXAMPLE = {
    "hinglish": "Shape of a good reply (placeholders): 'Is fee ka rate X% hai, minimum AED A aur maximum AED B hai [1].' ",
    "hi": "Shape of a good reply (placeholders): 'इस शुल्क की दर X% है, न्यूनतम AED A और अधिकतम AED B है [1]।' ",
    "ar": "Shape of a good reply (placeholders): 'معدل هذه الرسوم X%، والحد الأدنى AED A والحد الأقصى AED B [1].' ",
}


class LanguageLLM:
    """Wraps any LLM. Everything not defined here (name, model, configured, ...) is passed to the wrapped model."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def generate(self, system: str, user: str) -> str:
        m = _QUESTION.search(user)
        question = m.group(1) if m else ""
        lang = FORCE_LANG.get() or detect(question)
        if lang == "en":
            return self.inner.generate(system + "\n" + _RULE_ANY, user)
        reply = digits_to_ascii(self.inner.generate(system + "\n" + _RULE_NON_EN.format(lang=describe(lang), example=_EXAMPLE.get(lang, ""), script=_SCRIPT.get(lang, "")), user))
        if _NOT_STATED_TOKEN.search(reply) or (not _MARKER.search(reply) and not re.search(r"\d", reply) and _NOT_STATED_WORDS.search(reply)):
            docs = "uploaded document" in system or "supplied document" in system
            return "This is not stated in the supplied document." if docs else "This is not stated in the Key Facts Statement."
        return reply


class LanguageRouter:
    def __init__(self, inner):
        self.inner = inner

    def route(self, question: str) -> Route:
        r = self.inner.route(question)
        if (FORCE_LANG.get() or detect(question)) == "en":
            return r
        return Route(None, None, detect_products(question), "none (intent classifier is English-only)")


def localize(a: Answer, lang: str) -> Answer:
    """Translate the assistant's OWN fixed texts on a finished Answer. English (and unsupported languages) are left exactly as they are."""
    if lang == "en":
        return a
    a.flags = list(a.flags) + [f"language:{lang}"]
    docs = a.scope != "kfs"
    suffix = "_docs" if docs else ""
    new = None
    if a.status == "SAFETY":
        if "sponsor_text_missing" in a.flags:
            new = t("safety", lang, a.text)                      # neutral hand-over; no sponsor text exists yet
        else:
            # The sponsor-approved text is never translated by software. If the sponsor supplied an approved version in this language
            # (data/sponsor_texts.json: <key>_hinglish / _hi / _ar) it is used as written; otherwise the approved English text stays.
            key = "lost_card_block_instruction" if a.reason == "lost_or_stolen_card" else "fraud_instruction"
            new = safety.sponsor_texts().get(f"{key}_{lang}") or None
    elif a.status == "REFUSED":
        key = a.reason + suffix
        new = t(key, lang, "") or t(a.reason, lang, "") or None
    elif a.status == "OUT_OF_SCOPE":
        new = t("out_of_scope", lang, a.text)
    elif a.status == "NOT_COVERED":
        new = t("not_covered" + suffix, lang, a.text)
    elif a.status in ("GUARDRAIL_BLOCKED", "CITATION_BLOCKED", "LLM_UNAVAILABLE"):
        new = t("blocked", lang, a.text)
    elif a.status == "FACTS_NOT_VERIFIED":
        new = t("unverified" + suffix, lang, a.text)
    elif a.status == "NOT_STATED":
        new = t("not_stated" + suffix, lang, a.text)
    if new:
        a.text = new
    if a.notice:
        a.notice = t("notice_docs" if docs else "notice_unverified", lang, a.notice)
    if a.status == "ANSWERED" and not answer_matches(lang, a.text):
        a.warnings = list(a.warnings) + [dict(code="answer_language_mismatch", detail=f"the question was in {lang} but the reply does not look like it")]
    return a
