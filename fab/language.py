"""Which language did the customer write in, so the answer can come back in it.

Supported and tested: English (en), Hinglish (hinglish = Hindi written in Roman letters, mixed with English words), Hindi in Devanagari (hi).
Detected but only partly supported: Arabic (ar): the answer model replies in Arabic, the safety rules know common Arabic lost-card and fraud words, and the fixed texts
(refusals, notices, fallbacks) exist in Arabic, but ALL translations are AI-written and unreviewed by a native speaker or the bank. Any other language
gets English fixed texts; the answer model is still told to reply in the language of the question.

Detection is a plain heuristic (script share, and a list of Hindi words that are not English words). It can be wrong for very short or mixed
questions. It decides wording only; it never changes what facts an answer may use.
"""
from __future__ import annotations

import re
from contextvars import ContextVar

# The language of the customer's CURRENT message as decided by the caller (it may inherit the conversation's language). When set, it overrides detection
# inside the answer-model wrapper and the router wrapper, which only see the rewritten question text.
FORCE_LANG: ContextVar[str | None] = ContextVar("FORCE_LANG", default=None)

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_ARABIC = re.compile(r"[؀-ۿݐ-ݿ]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

# Hindi words written in Roman letters that are NOT also common English words ("hi", "me", "to", "main", "do", "so" are left out on purpose).
HINGLISH_WORDS = frozenset("""
hai hain hoon ho hoga hogi honge hota hoti hote hua hui gaya gayi gaye raha rahi rahe tha thi
kya kaise kaisa kaisi kitna kitni kitne kab kyun kyu kaun kahan kidhar
mera meri mere hamara humara apna apni apne aap aapka aapki aapke mujhe mujhko humein
karna karne karo karein kare karun kijiye kar sakta sakti sakte milega milegi milta milti lagta lagti lagega lagegi
chahiye chahta chahti batao batayein bataiye bata samjhao samjhaiye dijiye dein diya liya lena dena
nahi nahin kuch koi sab zyada bahut bohot thoda poora pura
wala wali wale liye mein tak aur lekin agar toh bhi yeh woh isliye kyunki abhi pehle baad jaldi sirf
paise paisa rupaye rupay kitna
iske isko iska iski isme isse uske usko uska uski usme mai btao bta bataye batayiye baare samjha dekho dikhao kuchh kyon
humko tumhara tumhare aapko unka unki unke kabhi hamesha thoda
namaste namaskar shukriya shukria dhanyavad alvida madad
""".split())

_WORD = re.compile(r"[a-z]+")


def detect(text: str) -> str:
    letters = _LETTER.findall(text)
    if not letters:
        return "en"
    n = len(letters)
    if len(_DEVANAGARI.findall(text)) / n >= 0.3:
        return "hi"
    if len(_ARABIC.findall(text)) / n >= 0.3:
        return "ar"
    words = _WORD.findall(text.lower())
    hits = sum(1 for w in words if w in HINGLISH_WORDS)
    if hits >= 2 or (hits >= 1 and len(words) <= 5):
        return "hinglish"
    return "en"


DESCRIPTIONS = {
    "en": "English",
    "hinglish": "Hinglish: Hindi written in Roman (English) letters, mixed with common English words, the way the customer wrote",
    "hi": "Hindi in Devanagari script",
    "ar": "Arabic",
}


def describe(lang: str) -> str:
    return DESCRIPTIONS.get(lang, "the same language and script as the customer's question")


_DIGITS = {**{0x0966 + i: str(i) for i in range(10)},        # Devanagari  ० १ २ ...
           **{0x0660 + i: str(i) for i in range(10)},        # Arabic-Indic ٠ ١ ٢ ...
           **{0x06F0 + i: str(i) for i in range(10)}}        # Extended Arabic-Indic ۰ ۱ ۲ ...


def digits_to_ascii(text: str) -> str:
    """Devanagari and Arabic-Indic digits become 0-9. Without this a figure written as '१०,५००' would slip past every number check."""
    return text.translate(_DIGITS)


def answer_matches(lang: str, answer: str) -> bool:
    """A rough check that the reply is in the language that was asked for. Used for a warning only, never to block an answer."""
    if lang == "hi":
        letters = _LETTER.findall(answer)
        return bool(letters) and len(_DEVANAGARI.findall(answer)) / len(letters) >= 0.3
    if lang == "ar":
        letters = _LETTER.findall(answer)
        return bool(letters) and len(_ARABIC.findall(answer)) / len(letters) >= 0.3
    if lang == "hinglish":
        return any(w in HINGLISH_WORDS for w in _WORD.findall(answer.lower()))
    return True
