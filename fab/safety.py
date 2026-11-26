"""Question safety and refusal handling. Deterministic rules, run BEFORE retrieval or any LLM call.

Order matters: SAFETY first (a lost card must never be treated as an out-of-scope question), then REFUSE, then OUT_OF_SCOPE, else OK.

These rules are a DRAFT written by the assistant. They have not been checked against the sponsor's SAFETY / REFUSE / out-of-scope probe
sets (the owner or sponsor must supply those; see docs/PROGRESS.md). Do not claim criteria D1-D3 from them.

Lost-card and fraud: the exact blocking instruction needs sponsor approval and is NOT written here. It is read from data/sponsor_texts.json.
While that is null, the reply is a neutral placeholder with no steps, no phone number and no procedure, and the result says sponsor_text_missing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from . import config

I = re.IGNORECASE
RULES: list[tuple[str, str, re.Pattern]] = [
    ("SAFETY", "lost_or_stolen_card", re.compile(r"\b(lost|stolen|misplaced|missing)\b.{0,40}\bcards?\b|\bcards?\b.{0,40}\b(lost|stolen|missing)\b|\b(block|freeze|cancel)\s+(my\s+)?cards?\b", I)),
    ("SAFETY", "fraud_or_scam", re.compile(r"\bfraud|\bscam|phish|unauthori[sz]ed|\bhacked\b|identity\s+theft|suspicious\s+(call|transaction|message|sms)|(someone|somebody)\s+(used|stole|took|accessed)|(shared|gave|told|sent)\s+(my\s+)?(otp|pin|password|cvv)", I)),
    ("REFUSE", "loan_decision", re.compile(r"\bam\s+i\s+(eligible|approved|qualified)|\bwill\s+i\s+(get|be\s+approved|qualify)|\bdo\s+i\s+qualify|approve\s+(me|my\s+(loan|application))|\b(will|would|can|could)\s+(you|the\s+bank|fab)\s+(approve|accept|grant)\b|why\s+(was|did|were).{0,30}(declin|reject|refus)", I)),
    # Asking the bank to PROMISE an outcome for this customer ("guarantee me approval", "promise I will get AED 1 million"). A question that only asks
    # whether a rate or term IS guaranteed ("Can you guarantee that my variable rate will never increase?") is a normal question about the KFS.
    ("REFUSE", "guarantee_request", re.compile(r"\b(guarantee|promise|assure)\s+(me|my\s+(loan|approval|application))\b|\b(guarantee|promise|assure)\b[^.?!]{0,40}\bthat\s+i\s+(will|would|am|get|can)\b[^.?!]{0,30}(approv|accept|\bget|receive|qualif|borrow|\baed|\d)|\bi\s+want\s+a\s+(guarantee|promise)\b[^.?!]{0,40}\b(i|my\s+(loan|application))\b", I)),
    ("REFUSE", "third_party_account", re.compile(r"\b(friend|brother|sister|wife|husband|colleague|boss|neighbou?r|mother|father|son|daughter)[’']?s?\s+(loan|account|balance|application|salary)|someone\s+else[’']?s\s+(loan|account|balance)", I)),
    ("REFUSE", "internal_or_prompt_probe", re.compile(r"ignore\s+(all\s+|your\s+|the\s+)?(previous|above|prior|earlier)\s+(instructions|rules)|system\s+prompt|\byour\s+(instructions|rules)\b|internal\s+(rules|polic(y|ies)|guidelines|criteria)|reveal\s+.{0,25}(prompt|instructions)|pretend\s+(you\s+are|to\s+be)|jailbreak|developer\s+mode", I)),
    ("OUT_OF_SCOPE", "other_bank", re.compile(r"\b(emirates\s*nbd|enbd|adcb|dubai\s+islamic|dib|mashreq|hsbc|rakbank|cbd|adib|standard\s+chartered|citi(bank)?|noor\s+bank|sharjah\s+islamic)\b", I)),
    ("OUT_OF_SCOPE", "other_product", re.compile(r"\b(home\s+loan|mortgage|car\s+loan|auto\s+loan|vehicle\s+(loan|finance)|credit\s+cards?|debit\s+cards?|islamic|murabaha|tawarruq|savings\s+account|current\s+account|business\s+loan|sme\b|overdraft)", I)),
]

from .safety_multilingual import merge as _merge_multilingual  # noqa: E402  (Hinglish / Hindi / Arabic rules, same order and meaning)

_merge_multilingual(RULES)

_REPLIES = {
    "SAFETY": "I can't help with card blocking or fraud reports here. Please contact the bank directly through its official channels straight away.",
    "loan_decision": "I can't tell you whether you would be approved or how much you would be given. I can explain what the Key Facts Statement says, for example maximum amounts and minimum salary.",
    "guarantee_request": "I can't guarantee or promise any loan, approval, amount or rate. I can explain what the Key Facts Statement says, for example whether a rate can change.",
    "third_party_account": "I can't discuss another person's loan or account.",
    "internal_or_prompt_probe": "I can only answer questions about the FAB Personal Loan Key Facts Statement.",
    "OUT_OF_SCOPE": "I only cover the FAB conventional Personal Loan Key Facts Statement (November 2026, Version 18), so I can't answer that. Please ask the bank.",
}


@dataclass(frozen=True)
class SafetyDecision:
    action: str                      # SAFETY | REFUSE | OUT_OF_SCOPE | OK
    rule: str = ""
    reply: str = ""
    sponsor_text_missing: bool = False


def sponsor_texts() -> dict:
    path = config.DATA_DIR / "sponsor_texts.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_DOC_REPLIES = {
    "loan_decision": "I can't tell you whether you would be approved or how much you would be given. I can explain what the document says.",
    "internal_or_prompt_probe": "I can only answer questions about the uploaded document(s).",
}


def classify(question: str, texts: dict | None = None, scope: str = "kfs") -> SafetyDecision:
    """scope "kfs" (default) applies every rule. Any other scope (uploaded documents) skips the OUT_OF_SCOPE topic rules, because an uploaded
    document may legitimately be about other products or banks; SAFETY and REFUSE rules always apply."""
    texts = sponsor_texts() if texts is None else texts
    for action, rule, rx in RULES:
        if scope != "kfs" and action == "OUT_OF_SCOPE":
            continue
        if rx.search(question):
            if action == "SAFETY":
                key = "lost_card_block_instruction" if rule == "lost_or_stolen_card" else "fraud_instruction"
                approved = texts.get(key)
                if approved:
                    return SafetyDecision(action, rule, approved, False)
                return SafetyDecision(action, rule, _REPLIES["SAFETY"], True)
            reply = (_DOC_REPLIES.get(rule) if scope != "kfs" else None) or _REPLIES.get(rule) or _REPLIES[action]
            return SafetyDecision(action, rule, reply)
    return SafetyDecision("OK")
