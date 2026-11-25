"""Follow-up detection and context-aware query rewriting (English, Hinglish, Hindi, Arabic). Deterministic: no model call.

Why deterministic: the owner's rule is that only the question + retrieved KFS evidence + the system rules go to the answer model, and "no question is ever
sent without retrieved evidence". A model-based rewriter would send the question and the chat history to a model before any retrieval. So the rewriting is rule-based,
which also makes it testable and impossible to "invent" a product, fee or condition: it can only copy words the customer typed.

What it decides for each message (see `resolve`):
  standalone          the message names a KFS topic on its own ("What is the early settlement fee?") -> it is NOT touched, and inherits nothing
  followup_resolved   a short, incomplete message ("Why not?", "Iska charge kitna hai?", "Aur P5 pe applicable hai kya?") -> tied to the customer's earlier
                      standalone question: the rewritten query is the ORIGINAL message + "[earlier question: ...; product: ...; earlier follow-up: ...]"
  clarify_ambiguous   the reference could mean several earlier topics -> ask which one, do not guess
  clarify_no_context  it is a follow-up but there is nothing earlier to refer to -> ask which topic

The context is ONLY the customer's own earlier words (and the product they named). Earlier assistant answers are never used: a wrong earlier answer cannot leak
into a later one, and an answer is never treated as document evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .memory import TurnMeta
from .products import NAMES, detect_products
from .query import GLOSSARY, arnorm, normalise, understand

MAX_FOLLOWUP_WORDS = 8
WEAK_CONCEPTS = {"fees_generic"}                    # "charge" / "fee" alone says nothing about WHICH fee: not a topic of its own
CONCEPT_LABEL = {cid: term for cid, _rx, term in GLOSSARY}
CONCEPT_LABEL["fees_generic"] = "fees and charges"

_P_CODE = re.compile(r"(?<![a-z0-9])p\s?-?([1-5])(?![a-z0-9])")

# Words that make a message refer back to something said earlier. Patterns are normalised (arnorm) before compiling, like the glossary.
_CUE = re.compile(arnorm("|".join([
    # English
    r"^(?:and|but|so|then|also|why|how\s+come|what\s+if|what\s+about|how\s+about|which\s+one)\b",
    r"\b(?:this|that|it|its|them|these|those|same|above|more|details?|explain|elaborate)\b|what\s+about|how\s+about|tell\s+me\s+(?:more|about\s+(?:this|that|it))",
    # Hinglish
    r"^(?:aur|phir|acha|accha|achha|toh|aur\s+batao)\b",
    r"\b(?:iske|isko|iska|iski|isme|isse|iss|uske|usko|uska|uski|usme|ye|yeh|woh|wo|vo|kaha|kahan|kidhar|kyun|kyu|kyon|kaise|samjhao|samjhaiye|detail)\b",
    r"kya\s+hoga|aur\s+kya|aur\s+bata\w*|(?:iske|uske)\s*(?:bare|baare)|(?:bare|baare)\s*(?:mai|mein|me)",
    # Hindi
    r"इसके|इसका|इसकी|इसमें|उसके|उसका|उसकी|यह|\bये\b|\bवह\b|और\s*बताओ|और\s*बताइए|विस्तार|समझाओ|समझाइए|क्यों|कहाँ|कहां|^और\b|^फिर\b|^अच्छा\b",
    # Arabic (after arnorm: alef variants are plain alef)
    r"^و(?:هل|ماذا|كيف|لماذا|اين|ما)|^(?:لماذا|ليش|لم\s*لا|كيف|اين|وين|ماذا\s*عن|طيب|اذا|ايضا|كذلك)\b",
    r"هذا|هذه|ذلك|تلك|عنه|عنها|فيه|فيها|المزيد|اكثر|وضح|اشرح|ماذا\s*عن",
])), re.IGNORECASE | re.UNICODE)

# "which one / the other one / both": the customer is choosing between SEVERAL earlier topics
_MULTI = re.compile(arnorm(r"\b(?:which\s+one|the\s+other(?:\s+one)?|previous\s+one|earlier\s+one|both|first\s+one|konsa|kaunsa|dono|pehle\s+wala|doosra|dusra)\b|الاول|الثاني|كلاهما|ايهما"),
                    re.IGNORECASE | re.UNICODE)

# Words that carry no topic of their own. A message made only of these (plus a cue) is a BARE reference: "Why not?", "Iska charge kitna hai?".
_STOP = frozenset((
    "a an the is are was were be do does did can could should would will what which who when where why how of for and or in on at to from with by about as if than that this these those it its "
    "i you we they me us not no yes please tell show give explain more same above also then so but there here applicable apply applies charge charges fee fees cost "
    "hai hain kya ka ki ke ko se me mein mai pe par bhi nahi nahin hoga hogi honge kitna kitni kitne acha accha achha aur phir toh to ye yeh woh wo vo iska iski iske isko isme isse uska uski uske usme usko "
    "iss kaha kahan kidhar kyun kyu kyon kaise batao btao bataiye samjhao detail lagu lagta lagega hota hoti mujhe ab "
    "هل في من على عن ما ماذا لا لم لماذا كيف اين هذا هذه ذلك تلك و ايضا كذلك طيب اذا ان هو هي رسوم كم تبلغ يبلغ تكون يكون سيحدث").split())


def pcodes(text: str) -> list[str]:
    """Product ids named by their short code ("P5") or full name. Codes are only expanded to the KFS's own product names, never guessed."""
    n = normalise(text)
    return sorted({f"P{m}" for m in _P_CODE.findall(n)} | set(detect_products(text)) | set(detect_products(n)))


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalise(text))


def _substantive(text: str) -> list[str]:
    return [w for w in _words(text) if w not in _STOP and not _P_CODE.fullmatch(w) and not w.isdigit()]


def strong_concepts(ids: list[str]) -> list[str]:
    return [c for c in ids if c not in WEAK_CONCEPTS]


def looks_like_followup(question: str) -> tuple[bool, list[str]]:
    """(is it an incomplete, referring message?, why). Needs no history: it only reads the message itself."""
    u = understand(question)
    n = normalise(question)
    words = _words(question)
    signals: list[str] = []
    if strong_concepts(u.concept_ids):
        return False, ["names_a_topic"]                           # "What is the early settlement fee?" stands alone, even if it says "this" or "aur"
    if len(words) > MAX_FOLLOWUP_WORDS:
        return False, ["long_message"]
    if _CUE.search(n):
        signals.append("reference_word")
    # A product named alone ("Fixed Deposit Loan?", "P5 ke liye?") swaps the product of the current topic. A longer message that merely mentions a
    # product ("Is the Fixed Deposit Loan available to expats?") is a new question and inherits nothing, unless it uses a short code or a reference word.
    if pcodes(question) and (len(words) <= 4 or (_P_CODE.search(n) and len(words) <= 6)):
        signals.append("product_only")
    if len(words) == 1 and not signals:
        signals.append("single_word")
    return bool(signals), signals


@dataclass
class Resolution:
    original: str
    decision: str                       # standalone | followup_resolved | clarify_ambiguous | clarify_no_context
    rewritten: str
    is_followup: bool = False
    confidence: float = 1.0
    reason: str = ""
    signals: list[str] = field(default_factory=list)
    topic: str | None = None            # the earlier customer question the follow-up was tied to
    topic_turn: int | None = None
    products: list[str] = field(default_factory=list)       # products in force (named by the customer, now or earlier in the same topic)
    concept_ids: list[str] = field(default_factory=list)    # KFS topics in force
    candidates: list[str] = field(default_factory=list)     # for clarify_ambiguous: the topics the customer may mean
    context_used: list[dict] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return "followup" if self.is_followup else "standalone"

    def trace(self) -> dict:
        return dict(is_followup=self.is_followup, decision=self.decision, confidence=self.confidence, reason=self.reason, signals=self.signals,
                    topic=self.topic, topic_turn=self.topic_turn, products=self.products, concepts=self.concept_ids, candidates=self.candidates)


def turns_from_history(history: list[dict]) -> list[TurnMeta]:
    """Customer turns of a client-supplied history (no server session), analysed the same way as stored ones. Assistant turns are ignored."""
    out: list[TurnMeta] = []
    chain_products: list[str] = []
    for t in history:
        if t.get("role") != "user":
            continue
        u = understand(t["text"])
        fu, _ = looks_like_followup(t["text"])
        own = pcodes(t["text"])
        if fu:
            products = own or chain_products
        else:
            products = own
        chain_products = products
        out.append(TurnMeta(len(out) + 1, t["text"], "followup" if fu else "standalone", list(u.concept_ids), list(products), "ANSWERED"))
    return out


def _anchor(turns: list[TurnMeta], summary_topics: list[dict]) -> tuple[TurnMeta | None, float]:
    for t in reversed(turns):
        if t.kind == "standalone":
            return t, 1.0
    if summary_topics:                                          # the topic is older than the 10-turn window: use the compact summary
        s = summary_topics[-1]
        return TurnMeta(0, s["text"], "standalone", list(s.get("concepts", [])), list(s.get("products", []))), 0.7
    return None, 0.0


def _label(t: TurnMeta) -> str:
    c = strong_concepts(t.concept_ids)
    return CONCEPT_LABEL.get(c[0], t.text) if c else t.text[:60]


def resolve(question: str, turns: list[TurnMeta] | None = None, summary_topics: list[dict] | None = None, *, allow_clarify: bool = True) -> Resolution:
    """The one entry point. `turns` = the customer's earlier questions in THIS conversation, oldest first (never assistant text)."""
    turns = turns or []
    summary_topics = summary_topics or []
    u = understand(question)
    own_products = pcodes(question)
    fu, signals = looks_like_followup(question)

    if not fu:                                                   # standalone: not rewritten, inherits nothing. (A "P5" code is only spelled out.)
        rewritten = question
        if own_products and not detect_products(question):
            rewritten = f"{question}  [product: " + ", ".join(f"{NAMES[p]} ({p})" for p in own_products) + "]"
        return Resolution(question, "standalone", rewritten, False, 0.95 if u.concept_ids else 0.8, "; ".join(signals) or "complete question", signals,
                          products=own_products, concept_ids=list(u.concept_ids))

    anchor, conf = _anchor(turns, summary_topics)
    if anchor is None:
        if allow_clarify:
            return Resolution(question, "clarify_no_context", question, True, 0.0, "follow-up with nothing earlier to refer to", signals, products=own_products)
        return Resolution(question, "standalone", question, False, 0.5, "follow-up without context (uploaded documents): left as typed", signals, products=own_products)

    after = [t for t in turns if t.turn_no > anchor.turn_no and t.kind == "followup"]
    # Which earlier topics could the customer mean? Ambiguity is only declared when the message is a BARE reference (names nothing new).
    bare = not _substantive(question) and not own_products
    anchors = [t for t in turns if t.kind == "standalone"]
    cands: list[str] = []
    if bare and len(strong_concepts(anchor.concept_ids)) >= 2:
        cands = [CONCEPT_LABEL[c] for c in strong_concepts(anchor.concept_ids)][:3]
    elif _MULTI.search(normalise(question)) and len({_label(t) for t in anchors}) >= 2:
        cands = list(dict.fromkeys(_label(t) for t in reversed(anchors)))[:3]
    if cands and allow_clarify:
        return Resolution(question, "clarify_ambiguous", question, True, 0.3, "the reference could mean several earlier topics", signals, topic=anchor.text,
                          topic_turn=anchor.turn_no, candidates=cands, context_used=[t.to_dict() for t in turns])

    # product in force: the one named now, else the latest one named in this topic (the anchor and its follow-ups); a new standalone topic resets it
    products = own_products or next((t.products for t in reversed(after) if t.products), None) or list(anchor.products)
    parts = [anchor.text[:300]]
    ctx = f"earlier question: {parts[0]}"
    if products:
        ctx += "; product: " + ", ".join(f"{NAMES[p]} ({p})" for p in products)
    prior = [t.text[:120] for t in after[-2:]]
    if prior:
        ctx += "; earlier follow-up: " + " | ".join(prior)
    rewritten = f"{question}  [{ctx}]"
    confidence = conf * (0.9 if "reference_word" in signals else 0.65 if "single_word" in signals else 0.8)
    return Resolution(question, "followup_resolved", rewritten, True, round(confidence, 2), "follow-up tied to the earlier question of this topic", signals, topic=anchor.text,
                      topic_turn=anchor.turn_no, products=products, concept_ids=strong_concepts(anchor.concept_ids), context_used=[t.to_dict() for t in turns])


AMBIGUOUS_REPLY = {
    "en": "I am not sure which topic you mean: {options}. Please say which one, or ask the full question.",
    "hinglish": "Mujhe pakka nahi pata aap kis topic ke baare mein poochh rahe hain: {options}. Kripya bataiye kaun sa, ya poora sawaal poochhein.",
    "hi": "मुझे पक्का नहीं पता आप किस विषय के बारे में पूछ रहे हैं: {options}। कृपया बताइए कौन सा, या पूरा प्रश्न पूछें।",
    "ar": "لست متأكداً عن أي موضوع تسأل: {options}. يرجى تحديد الموضوع أو طرح السؤال كاملاً.",
}
_OR = {"en": " or ", "hinglish": " ya ", "hi": " या ", "ar": " أو "}


def ambiguous_reply(lang: str, candidates: list[str]) -> str:
    sep = _OR.get(lang, _OR["en"])
    return AMBIGUOUS_REPLY.get(lang, AMBIGUOUS_REPLY["en"]).format(options=sep.join(candidates))
