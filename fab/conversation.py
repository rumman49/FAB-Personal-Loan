"""Make the assistant behave like a chatbot: it remembers the conversation, understands follow-ups, keeps the customer's language, and answers
greetings, thanks and "what can you do" itself.

What it does (follow-up resolution now lives in fab/followup.py, memory in fab/memory.py; all deterministic: no extra model call, so no extra cost, delay or rate limit):
  * FOLLOW-UPS. "kya hai ye" / "iske bare mai btao" / "tell me more" mean nothing alone. If a message is short, names no KFS topic or product, and contains a
    reference word (this, that, iske, ye, इसके, هذا ...), it is tied to the customer's EARLIER question: the search and the answer model get the follow-up
    plus "[earlier question: ...]". Only what the customer typed is used as context; no earlier answer text is fed back, so a wrong earlier answer cannot
    leak into a later one. The evidence rules are unchanged: every answer still comes only from the KFS evidence and is checked as before.
  * LANGUAGE. The language of a message is detected; a very short Roman-letter message with no clear language inherits the language of the
    conversation (so "iske bare mai btao" after a Hinglish message stays Hinglish).
  * A follow-up with nothing to refer to ("kya hai ye" as the first message) gets a polite "which topic do you mean?" with examples, not a random search.
  * Greetings, thanks, goodbye and "what can you do" get a friendly fixed reply (never for a safety message: safety rules are checked first by the caller).
The wording of the fixed replies (Hinglish, Hindi, Arabic) is AI-written and NOT reviewed by a native speaker or the bank.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .followup import Resolution, ambiguous_reply, resolve, turns_from_history
from .language import detect
from .memory import TurnMeta
from .query import arnorm, normalise, understand

MAX_HISTORY_TURNS = 8
MAX_TURN_CHARS = 600

_REPLIES = {
    "greeting": {
        "en": "Hello! I answer questions about the FAB Personal Loan Key Facts Statement (version 18, November 2026): fees, interest rates, maximum amounts, eligibility, loan period and more. What would you like to know?",
        "hinglish": "Namaste! Main FAB Personal Loan Key Facts Statement (version 18, November 2026) ke baare mein sawaalon ke jawab deta hoon: fees, interest rate, maximum amount, eligibility, loan period aur bahut kuch. Aap kya jaanna chahte hain?",
        "hi": "नमस्ते! मैं FAB Personal Loan Key Facts Statement (वर्ज़न 18, नवंबर 2026) से जुड़े प्रश्नों के उत्तर देता हूँ: फीस, ब्याज दर, अधिकतम राशि, पात्रता, लोन अवधि और बहुत कुछ। आप क्या जानना चाहते हैं?",
        "ar": "مرحباً! أجيب عن الأسئلة المتعلقة ببيان الحقائق الأساسية للقرض الشخصي من FAB (الإصدار 18، نوفمبر 2026): الرسوم، سعر الفائدة، الحد الأقصى للمبلغ، الأهلية، مدة القرض والمزيد. ماذا تريد أن تعرف؟"},
    "thanks": {
        "en": "You're welcome! Ask me anything else about the FAB Personal Loan Key Facts Statement.",
        "hinglish": "Aapka swagat hai! FAB Personal Loan Key Facts Statement ke baare mein kuch aur poochhna ho to batayein.",
        "hi": "आपका स्वागत है! FAB Personal Loan Key Facts Statement के बारे में कुछ और पूछना हो तो बताइए।",
        "ar": "على الرحب والسعة! اسألني أي شيء آخر عن بيان الحقائق الأساسية للقرض الشخصي من FAB."},
    "bye": {
        "en": "Goodbye! Come back any time with questions about the FAB Personal Loan.",
        "hinglish": "Alvida! FAB Personal Loan ke baare mein kabhi bhi poochh sakte hain.",
        "hi": "अलविदा! FAB Personal Loan के बारे में कभी भी पूछ सकते हैं।",
        "ar": "إلى اللقاء! يمكنك السؤال في أي وقت عن القرض الشخصي من FAB."},
    "help": {
        "en": "I can explain what the FAB Personal Loan Key Facts Statement says. For example: \"What is the processing fee?\", \"What is the maximum loan amount for the Fixed Deposit Loan?\", \"What minimum salary do I need?\". I cannot approve loans or give advice outside the document.",
        "hinglish": "Main FAB Personal Loan Key Facts Statement mein jo likha hai woh samjha sakta hoon. Jaise: \"Processing fee kitni hai?\", \"Fixed Deposit Loan ka maximum loan amount kitna hai?\", \"Minimum salary kitni chahiye?\". Main loan approve nahi kar sakta aur document ke bahar ki salah nahi de sakta.",
        "hi": "मैं FAB Personal Loan Key Facts Statement में जो लिखा है वह समझा सकता हूँ। जैसे: \"प्रोसेसिंग फीस कितनी है?\", \"Fixed Deposit Loan की अधिकतम लोन राशि कितनी है?\", \"न्यूनतम वेतन कितना चाहिए?\" मैं लोन मंज़ूर नहीं कर सकता और दस्तावेज़ से बाहर की सलाह नहीं दे सकता।",
        "ar": "يمكنني شرح ما ورد في بيان الحقائق الأساسية للقرض الشخصي من FAB. مثلاً: \"كم رسوم المعالجة؟\"، \"ما هو الحد الأقصى لمبلغ قرض الوديعة الثابتة؟\"، \"ما الحد الأدنى للراتب المطلوب؟\". لا أستطيع الموافقة على القروض أو تقديم نصائح خارج المستند."},
    "clarify": {
        "en": "Which topic do you mean? Please ask a full question, for example: \"What is the processing fee?\" or \"What is the maximum loan amount?\"",
        "hinglish": "Aap kis topic ke baare mein poochh rahe hain? Kripya poora sawaal poochhein, jaise: \"Processing fee kitni hai?\" ya \"Maximum loan amount kitna hai?\"",
        "hi": "आप किस विषय के बारे में पूछ रहे हैं? कृपया पूरा प्रश्न पूछें, जैसे: \"प्रोसेसिंग फीस कितनी है?\" या \"अधिकतम लोन राशि कितनी है?\"",
        "ar": "عن أي موضوع تسأل؟ يرجى طرح السؤال كاملاً، مثلاً: \"كم رسوم المعالجة؟\" أو \"ما هو الحد الأقصى لمبلغ القرض؟\""},
}
_SMALLTALK = {
    "greeting": re.compile(arnorm(r"^(?:hi+|hello+|hey+|good\s*(?:morning|afternoon|evening)|namaste|namaskar|नमस्ते|नमस्कार|salam|assalam\w*|السلام\s*عليكم|مرحبا|اهلا|هلا)"
                                  r"(?:\s+(?:there|bot|assistant|sir|madam|bhai|dost|ji))?[\s!.,?]*$"), re.IGNORECASE | re.UNICODE),
    "thanks": re.compile(arnorm(r"\bthank\w*|\bthx\b|shukriya|shukria|dhanyavad|धन्यवाद|शुक्रिया|شكرا|مشكور"), re.IGNORECASE | re.UNICODE),
    "bye": re.compile(arnorm(r"\b(?:bye|goodbye|good\s*bye|alvida)\b|phir\s*milte|अलविदा|مع\s*السلامه|وداعا"), re.IGNORECASE | re.UNICODE),
    "help": re.compile(arnorm(r"what\s+can\s+you\s+do|how\s+can\s+you\s+help|who\s+are\s+you|aap\s+kya\s+kar\s+sakte|tum\s+kaun|kya\s+kar\s+sakte\s+ho|madad\s+chahiye|mujhe\s+madad|help\s+me"
                              r"|आप\s*क्या\s*कर\s*सकते|आप\s*कौन|ماذا\s*يمكنك|من\s*انت|كيف\s*يمكنك\s*مساعدتي"), re.IGNORECASE | re.UNICODE),
}


@dataclass
class Prepared:
    lang: str                       # the language the answer must be in
    pipeline_question: str          # what the pipeline searches and answers (the question, plus "[earlier question: ...]" for a follow-up)
    followup: bool = False
    topic: str | None = None        # the earlier question a follow-up was tied to
    kind: str | None = None         # "greeting" | "thanks" | "bye" | "help" | "clarify" when no search is needed
    reply: str = ""                 # the fixed reply for `kind`
    resolution: Resolution | None = None   # how the follow-up / rewriting decision was made (for the trace)


def clean_history(history) -> list[dict]:
    """Keep the last few turns, trimmed. Anything that is not a plain user/assistant text turn is dropped."""
    out = []
    for t in (history or [])[-MAX_HISTORY_TURNS:]:
        try:
            role, text = str(t["role"]), str(t["text"]).strip()
        except (KeyError, TypeError):
            continue
        if role in ("user", "assistant") and text:
            out.append(dict(role=role, text=text[:MAX_TURN_CHARS]))
    return out


_ENGLISH_FUNCTION_WORDS = frozenset("a an the is are was were be do does did can could should would will what which who whom whose when where why how my your our their his her its "
                                   "of for and or in on at to from with by about as if than that this these those it i you we they me us not no yes please tell show give explain".split())


def conversation_language(question: str, user_turns: list[str]) -> str:
    """The customer's language. A very short Roman-letter message that looks like English inherits Hinglish from the last two user messages."""
    lang = detect(question)
    words = re.findall(r"[A-Za-z]+", question.lower())
    # Only a message with NO English function word can inherit ("iske bare mai btao"); "What is the processing fee?" is English whatever came before.
    if lang == "en" and words and len(words) <= 6 and not (set(words) & _ENGLISH_FUNCTION_WORDS):
        if any(detect(t) == "hinglish" for t in user_turns[-2:]):
            return "hinglish"
    return lang


def prepare(question: str, history=None, *, allow_chat: bool = True, turns: list[TurnMeta] | None = None, summary_topics: list[dict] | None = None) -> Prepared:
    """allow_chat=False (uploaded-document scope) skips the greeting / thanks / clarify replies, which talk about the KFS.
    `turns` = the customer's earlier questions from the server-side session memory (preferred); without it they are read from the client `history`."""
    hist = clean_history(history)
    if turns is None:
        turns = turns_from_history(hist)
    user_turns = [t.text for t in turns] if turns else []
    lang = conversation_language(question, user_turns)
    u = understand(question)
    words = len(re.findall(r"\w+", question))
    if allow_chat and not u.concepts and not u.products and words <= 8:
        norm = normalise(question)
        for kind in ("greeting", "thanks", "bye", "help"):
            if _SMALLTALK[kind].search(norm):
                return Prepared(lang, question, kind=kind, reply=_REPLIES[kind].get(lang, _REPLIES[kind]["en"]))
    res = resolve(question, turns, summary_topics, allow_clarify=allow_chat)
    if res.decision == "clarify_no_context":
        return Prepared(lang, question, followup=True, kind="clarify", reply=_REPLIES["clarify"].get(lang, _REPLIES["clarify"]["en"]), resolution=res)
    if res.decision == "clarify_ambiguous":
        return Prepared(lang, question, followup=True, topic=res.topic, kind="clarify", reply=ambiguous_reply(lang, res.candidates), resolution=res)
    return Prepared(lang, res.rewritten, followup=res.is_followup, topic=res.topic, resolution=res)
