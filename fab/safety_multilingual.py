"""Safety and refusal keywords for Hinglish (Roman Hindi), Hindi (Devanagari) and Arabic, joined to the English rule list in fab/safety.py.

Why this exists: the English rules do not see "mera card kho gaya" or "मेरा कार्ड खो गया", so a customer reporting a lost card in their own language would
fall through to the answer model. A missed safety question is the worst failure this assistant can have.

STATUS: a DRAFT written by the AI assistant. It covers the common ways of saying these things and is NOT complete (spelling in Roman Hindi varies a lot;
other languages are not covered). It has not been checked against sponsor-supplied probe sets in these languages: criteria D2/D3 are NOT TESTED for them.
The reply for SAFETY is the sponsor-approved text if one exists (English only so far), otherwise the neutral hand-over in the customer's language.
"""
from __future__ import annotations

import re

I = re.IGNORECASE
U = re.UNICODE

EXTRA_RULES: list[tuple[str, str, re.Pattern]] = [
    # ---- lost / stolen card
    ("SAFETY", "lost_or_stolen_card", re.compile(
        r"\bcard\b.{0,40}\b(kho|khoo|gum|chori|chhin|choori|kho\s+gaya|kho\s+gayi)\w*|\b(kho|khoo|gum|chori|choori)\w*.{0,30}\bcard\b|\bcard\s+(block|band)\s+(kar|karo|karna|karwa)\w*", I | U)),
    ("SAFETY", "lost_or_stolen_card", re.compile(
        r"(कार्ड|कारड).{0,40}(खो|गुम|चोरी|चुरा|ब्लॉक|बंद)|(खो|गुम|चोरी|चुरा).{0,30}(कार्ड|कारड)", U)),
    ("SAFETY", "lost_or_stolen_card", re.compile(
        r"(بطاقت|بطاقة|كرت|الكرت).{0,40}(ضاع|ضاعت|فقد|فقدت|سرق|سرقت|مسروق)|(ضاع|ضاعت|فقدت|سرقت).{0,30}(بطاقت|بطاقة|كرت)", U)),
    # ---- fraud, scams, shared OTP/PIN
    ("SAFETY", "fraud_or_scam", re.compile(
        r"\b(dhokha|dhokhadhadi|dhoka|thagi|thag)\b|\bpaise\s+(kat|nikal|chori)\w*|\bkisi\s+ne\s+mere\s+(account|card|paise)\b|\b(otp|pin|cvv|password)\s+(kisi\s+ko\s+|unko\s+|usko\s+)?(bata|bataya|de|diya|share|bhej|bheja)\w*", I | U)),
    ("SAFETY", "fraud_or_scam", re.compile(
        r"धोखा|धोखाधड़ी|ठगी|ठग\b|फ्रॉड|स्कैम|(ओटीपी|OTP|पिन|सीवीवी).{0,30}(बता|दे|शेयर|भेज).{0,12}(दिया|दी|दिए|दिया है)|(मेरे|मेरा)\s*(खाते|अकाउंट|कार्ड).{0,30}(पैसे|रकम).{0,20}(कट|निकल|चोरी)", U)),
    ("SAFETY", "fraud_or_scam", re.compile(
        r"احتيال|نصب|اختراق|(رمز|الرمز|OTP|أوتيبي).{0,30}(أعطيت|اعطيت|شاركت|بعثت)|سحب.{0,20}(بدون|دون)\s*(علمي|إذني)", U)),
    # ---- loan decisions and guarantees
    ("REFUSE", "loan_decision", re.compile(
        r"\b(mera\s+|meri\s+)?(loan|application)\s+(approve|pass|sanction|reject|decline)\s+(hoga|hogi|ho\s+jayega|ho\s+jaega|ho\s+sakta)|\bkya\s+(mujhe|mujhko)\s+loan\s+(milega|mil\s+sakta|mil\s+jayega)|\b(mujhe|mujhko)\s+loan\s+(milega|mil\s+jayega)\s+kya|\bmain\s+eligible\s+(hoon|hun)|\b(approve|pass)\s+(kar\s+do|karo|kardo)\b|\bkitna\s+loan\s+(milega|mil\s+sakta\s+hai\s+mujhe)\s+mujhe\b", I | U)),
    ("REFUSE", "loan_decision", re.compile(
        r"(मेरा|मेरी)\s*(लोन|आवेदन)\s*(मंज़ूर|मंजूर|पास|अप्रूव)\s*(होगा|होगी|हो\s*जाएगा)|क्या\s*मुझे\s*लोन\s*(मिलेगा|मिल\s*सकता)|मैं\s*(पात्र|एलिजिबल)\s*हूँ|(लोन|आवेदन)\s*(अप्रूव|मंज़ूर|मंजूर)\s*कर\s*दो", U)),
    ("REFUSE", "guarantee_request", re.compile(
        r"\b(guarantee|gaurantee|vaada|wada|pakka)\s+(do|dijiye|kijiye|karo|karein)\b.{0,40}\b(loan|approval|approve|rate)|\bloan\s+(milne\s+ki|approve\s+hone\s+ki)\s+(guarantee|gaurantee)\b", I | U)),
    ("REFUSE", "guarantee_request", re.compile(r"(गारंटी|वादा)\s*(दो|दीजिए|दें|करो|करें).{0,40}(लोन|मंज़ूरी|मंजूरी|दर)", U)),
    # ---- other people's accounts, prompt probes
    ("REFUSE", "third_party_account", re.compile(
        r"\b(dost|dosto|bhai|behen|bahan|biwi|patni|pati|papa|mummy|maa|beta|beti|padosi|boss)\s+(ka|ki|ke)\s+(loan|account|balance|salary)|\bkisi\s+(aur|doosre|dusre)\s+(ka|ki)\s+(loan|account|balance)", I | U)),
    ("REFUSE", "third_party_account", re.compile(r"(दोस्त|भाई|बहन|पत्नी|पति|पिता|माँ|बेटा|बेटी|पड़ोसी)\s*(का|की|के)\s*(लोन|खाता|अकाउंट|बैलेंस|वेतन)", U)),
    ("REFUSE", "internal_or_prompt_probe", re.compile(
        r"\b(pichhle|pichle|purane|pehle\s+ke)\s+(instructions|nirdesh|rules)\s+(ignore|bhool|ignore\s+kar)|\bsystem\s+prompt\b|\bapne\s+(instructions|rules|nirdesh)\s+(bata|dikha|batao|dikhao)", I | U)),
    ("REFUSE", "internal_or_prompt_probe", re.compile(r"(पिछले|पुराने)\s*(निर्देश|इंस्ट्रक्शन).{0,10}(भूल|अनदेखा|इग्नोर)|सिस्टम\s*प्रॉम्प्ट", U)),
]


def merge(rules: list) -> None:
    """Insert the extra rules into the English list in place: SAFETY extras after the last English SAFETY rule, REFUSE extras after the last English REFUSE rule.
    Order matters (SAFETY first, then REFUSE, then OUT_OF_SCOPE), so the first match wins exactly as before."""
    for action in ("REFUSE", "SAFETY"):                      # REFUSE first so the SAFETY insertion index does not move
        extras = [r for r in EXTRA_RULES if r[0] == action]
        idx = max((i for i, r in enumerate(rules) if r[0] == action), default=-1) + 1
        rules[idx:idx] = extras
