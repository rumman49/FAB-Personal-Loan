"""Understand a customer question before searching: which KFS concepts and which loan product does it name, in English, Hinglish, Hindi or Arabic?

Why: the KFS is in English, and the approved embedding model (e5) matches Roman-letter Hindi ("jaldi band karne") and Arabic product names poorly, while
a long question carries distractors ("AED 100,000 ka personal loan" pulls toward the maximum-amount row). So the question is read for KFS CONCEPTS and
PRODUCTS, and their canonical English KFS terms are produced as an extra search query. The original question is always kept and searched too: nothing is
translated away, and figures, currencies and product names are never altered.

The glossary is general KFS vocabulary (every fee, eligibility and term the document has), written once. It contains no question, no answer and no figure.
It is a DRAFT: spelling variants in Roman Hindi are endless, so coverage is incomplete by nature; the multilingual test (fab/eval_multilingual.py) measures
what it achieves. Arabic text is normalised first (diacritics, tatweel, alef and ya variants) so spelling variants match one pattern.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .language import detect, digits_to_ascii
from .products import NAMES, detect_products

_ARABIC_MARKS = re.compile(r"[ً-ٰٟـ]")                      # harakat, dagger alef, tatweel
_ARABIC_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def arnorm(text: str) -> str:
    return _ARABIC_MARKS.sub("", text).translate(_ARABIC_MAP)


def normalise(text: str) -> str:
    """ASCII digits, Unicode-normalised, lower-case, Arabic spelling variants unified, letters (never digits) repeated 3+ times squeezed ("feeee" -> "fee")."""
    t = arnorm(unicodedata.normalize("NFKC", digits_to_ascii(text))).lower()
    return re.sub(r"([^\W\d_])\1{2,}", r"\1\1", t)          # letters only: "100,000" must never become "100,00"


# (concept id, pattern, canonical English KFS term). Patterns are written naturally and normalised with arnorm() before compiling.
_RAW: list[tuple[str, str, str]] = [
    ("processing_fee", r"processing\s*(?:fee|fees|charge|charges|shulk)|प्रोसेसिंग\s*(?:फीस|फ़ीस|शुल्क|चार्ज)|رسوم\s*(?:ال)?معالجة|رسوم\s*(?:ال)?إجراءات", "processing fee"),
    ("late_fee", r"late\s*(?:payment\s*)?(?:fee|fees|charge|charges|penalty|fine)|\bpenalty\b|jurmana|जुर्माना|(?:देर|लेट)\s*(?:से\s*)?(?:भुगतान\s*|पेमेंट\s*)?(?:फीस|शुल्क|चार्ज)"
                 r"|(?:der|late)\s*se\s*(?:payment|bhugtan)|رسوم\s*(?:ال)?تأخر|رسوم\s*(?:ال)?تأخير|غرامة\s*(?:ال)?تأخير|تأخر\s*(?:في\s*)?(?:ال)?سداد", "instalment late payment fee"),
    ("early_settlement", r"early\s*(?:settle\w*|closure|repay\w*|payoff|pay\s*off|close)|(?:pay|repay|clos|settl)\w*\s+(?:off\s+)?(?:my\s+|the\s+)?(?:loan\s+)?early|pre-?\s*clos\w*|foreclos\w*"
                         r"|(?:jaldi|jldi|jaldee|pehle|pahle|samay\s*se\s*pehle)\s*(?:se\s*)?(?:loan\s*)?(?:band|bandh|close|settle|chuk\w*|bharn\w*)|loan\s*(?:jaldi|pehle)"
                         r"|समय\s*से\s*पहले|जल्दी\s*(?:बंद|चुका|भर)|पहले\s*(?:से\s*)?बंद|سداد\s*(?:ال)?مبكر|(?:ال)?سداد\s*(?:ال)?مبكر|إغلاق\s*مبكر|(?:ال)?تسوية\s*(?:ال)?مبكرة|تسوية\s*مبكرة", "early settlement fee"),
    ("deferral", r"defer\w*|payment\s*holiday|(?:emi|kist|kisht|instalment|installment)\s*(?:skip|taal\w*|rok\w*)|किस्त\s*(?:टाल|रोक)|تأجيل", "instalment deferral fee"),
    ("rescheduling", r"reschedul\w*|restructur\w*|إعادة\s*جدولة|جدولة", "loan rescheduling fee"),
    ("cancellation", r"cancel\w*|cooling[\s-]*off|cooling\s*period|रद्द|कैंसल|إلغاء|فترة\s*(?:ال)?تراجع|(?:ال)?تراجع", "loan cancellation fee; cooling off period"),
    ("life_insurance", r"insurance|\bbima\b|\bbeema\b|बीमा|تأمين", "life insurance fee"),
    ("max_amount", r"max(?:imum)?\s*(?:loan\s*)?(?:amount|limit|rashi)|(?:loan\s*)?(?:amount|limit)\s*max\w*|zyada\s*se\s*zyada|adhi?k?tam|अधिकतम|ज़्यादा\s*से\s*ज़्यादा|ज्यादा\s*से\s*ज्यादा"
                   r"|kitna\s*(?:loan|amount)\s*(?:mil|le)\w*|\b(?:largest|biggest|highest)\s+(?:loan|amount)|\bmost\s+(?:i|one|we)\s+can\s+(?:borrow|get)|sabse\s*(?:zyada|bada)\s*(?:loan|amount)?|أكبر\s*مبلغ|أعلى\s*مبلغ|الحد\s*(?:ال)?أقصى\s*(?:ل)?(?:مبلغ|قيمة|لل)|أقصى\s*مبلغ|أقصى\s*حد\s*للقرض", "maximum loan amount"),
    ("min_salary", r"min(?:imum)?\s*(?:salary|income|vetan|tankhwah)|salary\s*(?:kitni|kitna|requirement|chahiye|honi)|न्यूनतम\s*(?:वेतन|सैलरी|आय)|कितनी\s*सैलरी"
                   r"|الحد\s*(?:ال)?أدنى\s*(?:ل)?(?:ل)?(?:راتب|الراتب|دخل|الدخل)|(?:ال)?راتب\s*(?:ال)?مطلوب|أدنى\s*راتب", "minimum salary eligibility"),
    ("service_length", r"length\s*of\s*service|job\s*tenure|how\s+long[^.?]{0,40}(?:worked|employed|employment|service|my\s+employer)|time\s+with\s+(?:my\s+)?employer|kaam\s*kiya|(?:employer|company)\s*(?:ke\s*saath|mein)[^.?]{0,25}(?:mahine|saal|months?)|कितने\s*(?:महीने|साल)\s*(?:से\s*)?(?:काम|नौकरी)|كم\s*(?:يجب\s*)?(?:أن\s*)?أعمل|لدى\s*صاحب\s*العمل|(?:kitne|kitni)\s*(?:saal|mahine|months?)\s*(?:se\s*)?(?:job|naukri)|नौकरी|مدة\s*(?:ال)?خدمة|مدة\s*(?:ال)?عمل", "minimum length of service"),
    ("loan_period", r"loan\s*(?:period|tenor|tenure|duration)|\btenor\b|\btenure\b|\bduration\b|kitne\s*(?:mahine|mahin|saal|months?)\s*(?:ke\s*liye|tak|ka)|कितने\s*(?:महीने|साल)|अवधि"
                    r"|مدة\s*(?:ال)?قرض|أقصى\s*مدة|مدة\s*(?:ال)?سداد|فترة\s*(?:ال)?قرض", "loan period maximum months"),
    ("grace", r"\bgrace\b|(?:pehli|first)\s*(?:instalment|installment|kist|kisht|emi)|पहली\s*(?:किस्त|क़िस्त|ईएमआई)|ग्रेस|فترة\s*(?:ال)?سماح|(?:ال)?قسط\s*(?:ال)?أول|أول\s*قسط", "first instalment grace period"),
    ("interest", r"interest|\bbyaj\b|\bbyaaj\b|\bvyaj\b|ब्याज|सूद|فائدة|نسبة\s*(?:ال)?ربح|معدل\s*(?:ال)?فائدة|سعر\s*(?:ال)?فائدة", "interest rate"),
    ("rate_type", r"fixed\s*or\s*(?:variable|floating)|variable\s*rate|\bfloating\b|ثابت\s*أم\s*متغير|متغير", "interest rate types fixed variable"),
    ("salary_transfer_required", r"salary\s*transfer\s*(?:required|zaroori|compulsory)|(?:bina|without)\s*salary\s*transfer|تحويل\s*(?:ال)?راتب\s*(?:مطلوب|إجباري)", "salary transfer to FAB required"),
    ("collateral", r"collateral|zamanat|ज़मानत|जमानत|ضمان|رهن", "collateral requirements"),
    ("complaint", r"complain\w*|shikay\w*|शिकायत|شكو\w*|شكاو\w*|سنداك|sanadak|ombudsman", "complaints resolution Sanadak ombudsman"),
    ("eligibility", r"eligib\w*|\byogya\w*|पात्र|أهلية|مؤهل", "eligibility"),
]
GLOSSARY = [(cid, re.compile(arnorm(pat), re.IGNORECASE | re.UNICODE), term) for cid, pat, term in _RAW]
_FEE_WORD = re.compile(arnorm(r"\bfees?\b|\bcharges?\b|shulk|शुल्क|फीस|फ़ीस|رسوم"), re.IGNORECASE | re.UNICODE)
_FEE_CONCEPTS = {"processing_fee", "late_fee", "early_settlement", "deferral", "rescheduling", "cancellation", "life_insurance"}


@dataclass
class Understanding:
    lang: str
    normalised: str
    concepts: list[str] = field(default_factory=list)        # canonical English KFS terms found, in the order they appear in the question
    concept_ids: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)        # KFS product ids named in the question (never guessed)
    english: str = ""                                         # concepts + product names: the extra, distraction-free search query ("" = nothing recognised)


def understand(question: str) -> Understanding:
    norm = normalise(question)
    hits = sorted(((m.start(), cid, term) for cid, rx, term in GLOSSARY if (m := rx.search(norm))), key=lambda t: t[0])
    ids, terms = [], []
    for _pos, cid, term in hits:
        if cid not in ids:
            ids.append(cid)
            terms.append(term)
    if not (set(ids) & _FEE_CONCEPTS) and _FEE_WORD.search(norm):
        ids.append("fees_generic")
        terms.append("fees and charges")
    products = sorted(set(detect_products(question)) | set(detect_products(norm)))
    english = "; ".join(terms + [NAMES[p] for p in products])
    return Understanding(detect(question), norm, terms, ids, products, english)
