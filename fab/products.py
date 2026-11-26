"""Find KFS product names in text. Shared by the router (what product does the question mention?) and the guardrails (which product does an
answer sentence talk about?).

This only recognises the KFS's OWN product names. It does NOT map the dataset's two labels ("personal loan with salary transfer" /
"personal loan without salary transfer") to the five KFS products: that mapping is a PENDING owner decision, and these two phrases are
deliberately matched to nothing. A question that does not name a KFS product is "unspecified", and the answer must not pick one for it.
"""
from __future__ import annotations

import re

NAMES = {
    "P1": "Salary Transfer Loan",
    "P2": "Salary Transfer Loan (employer not on approved list)",
    "P3": "New to Country / Employment Loan",
    "P4": "Rental Assignment Loan",
    "P5": "Fixed Deposit Loan",
}
_FLAGS = re.IGNORECASE
# English names first, then the common ways Hinglish (Roman Hindi), Hindi and Arabic speakers name the same five KFS products. Product names are
# matched, never translated away. The dataset's two labels ("personal loan with/without salary transfer") are still matched to nothing.
_P2 = re.compile(r"employer\s+(?:is\s+)?not\s+on|not\s+on\s+(?:the\s+|fab[’']?s\s+)?(?:approved|fab)|unlisted\s+employer"
                 r"|employer\s+(?:approved\s+list\s+(?:mein\s+)?)?nahi|नियोक्ता\s+(?:सूची\s+में\s+)?नहीं|صاحب\s*العمل\s*غير\s*(?:مدرج|معتمد|موجود)", _FLAGS)
_P3 = re.compile(r"new\s+to\s+(?:the\s+)?(?:country|uae|employment)|new\s+in\s+(?:the\s+)?uae|naye?\s+(?:uae|desh|country)"
                 r"|नए\s+(?:देश|यूएई|कर्मचारी)|الوافدين\s*الجدد|وافد\w*\s*جديد", _FLAGS)
_P4 = re.compile(r"rental\s+assignment|assignment\s+of\s+rental|rental\s+income\s+loan|loan\s+against\s+(?:my\s+)?rent|\bkiray\w*|किराय\w*"
                 r"|التنازل\s*عن\s*(?:ال)?[إا]يجار|قرض\s*(?:ال)?[إا]يجار", _FLAGS)
_P5 = re.compile(r"fixed\s+deposit|\bfd\s+loan\b|फिक्स्ड\s+डिपॉ?ज़?िट|फिक्स्ड\s+डिपाजिट|एफडी\s+लोन|الوديع[ةه]\s*الثابت[ةه]|وديع[ةه]\s*ثابت[ةه]", _FLAGS)
_P1 = re.compile(r"salary\s+transfer\s+(?:personal\s+)?loan|सैलरी\s+ट्रांसफर\s+लोन|قرض\s*تحويل\s*(?:ال)?راتب", _FLAGS)


def detect_products(text: str) -> list[str]:
    """Product IDs named in the text, in P1..P5 order. 'Salary Transfer Loan' alone is P1; the 'employer not on list' variant is P2 only."""
    found = set()
    if _P2.search(text):
        found.add("P2")
    elif _P1.search(text):
        found.add("P1")
    for pid, rx in (("P3", _P3), ("P4", _P4), ("P5", _P5)):
        if rx.search(text):
            found.add(pid)
    return sorted(found)
