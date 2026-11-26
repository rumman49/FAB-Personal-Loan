"""Evidence checks that run on a DRAFT answer, sentence by sentence, against the evidence the model was given.

Why this exists (see docs/PROGRESS.md, "Real-question failures 2026-11-25"):
  * figures were only compared as bare numbers. A figure could keep its value but lose its unit ("2.10" for "2.10%") or swap its role
    (a MINIMUM stated as the MAXIMUM) and still pass. `check_figures` compares value + unit + minimum/maximum role with the cited evidence.
  * a sentence with no figure could cite ANY evidence item, so an invented sentence ("This rule applies ... for all customers") dragged a wrong
    page into the Source line. `support_of` measures how much of a sentence's content is really in the evidence it cites, and
    `screen_sentences` removes sentences the evidence does not support.
  * the model added scope claims ("applies to all products") that the KFS does not state. `universal_claim` finds them.
  * a guardrail matched the bare word "guarantee" and blocked a correct answer that said a guarantee CANNOT be given. `guarantee_claims`
    separates "we guarantee ..." (a promise: blocked) from "... is not guaranteed" (what the KFS says: allowed).

Everything here is deterministic. Nothing is hard-coded for a particular question.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

I = re.IGNORECASE
_MARK = re.compile(r"\[(\d+)\]")
_MARKER_ONLY = re.compile(r"^(\s*\[\d+\])+[\s.]*$")

# ----------------------------------------------------------------------------------------------- sentences
def split_statements(answer: str) -> list[str]:
    """Sentences / bullet lines. A trailing citation such as ' [1]' stays with the sentence before it."""
    out: list[str] = []
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[\-•*])|\n+", answer):
        s = s.strip()
        if not s:
            continue
        if out and _MARKER_ONLY.match(s):
            out[-1] += " " + s
        else:
            out.append(s)
    return out


def markers_in(text: str, limit: int | None = None) -> list[int]:
    ms = sorted({int(m) for m in _MARK.findall(text)})
    return [m for m in ms if limit is None or 1 <= m <= limit]


# ----------------------------------------------------------------------------------------------- figures with unit and role
_NUM = r"\d[\d,]*(?:\.\d+)?"
_FIG = re.compile(rf"(?P<cur>AED\s*)?(?P<num>{_NUM})(?P<mult>\s*(?:million|thousand))?(?P<post>\s*%|\s*(?:business\s+days?|days?|months?|years?))?", I)
_MIN = re.compile(r"\b(minimum|min\.?|at\s+least|no\s+less\s+than|from)\b", I)
_MAX = re.compile(r"\b(maximum|max\.?|up\s+to|at\s+most|no\s+more\s+than|capped\s+at|cap\s+of)\b", I)


@dataclass(frozen=True)
class Figure:
    value: float
    unit: str           # "AED", "%", "month", "day", "business_day", "year" or "" (not stated)
    role: str           # "min", "max" or "" (no qualifier in front of it)
    text: str


def _unit(m: re.Match) -> str:
    post = (m.group("post") or "").strip().lower()
    if post == "%":
        return "%"
    if post:
        return re.sub(r"s$", "", post).replace(" ", "_")
    return "AED" if m.group("cur") else ""


def figures_in(text: str) -> list[Figure]:
    """Figures with the unit written next to them and the minimum/maximum word written just before them. Citation markers are ignored."""
    t = re.sub(r"\[\d+\]", " ", text)
    t = re.sub(r"(?im)^\s*source:.*$", " ", t)
    t = re.sub(r"\bpages?\s+\d+(?:\s*(?:,|and|-|–)\s*\d+)*", " ", t, flags=I)
    t = re.sub(r"version\s+\d+|november\s+2026", " ", t, flags=I)
    t = re.sub(r"(?m)^\s*\d+[.)]\s", " ", t)
    out: list[Figure] = []
    prev_end = 0
    for m in _FIG.finditer(t):
        raw = m.group("num")
        if not raw.strip(",."):
            continue
        v = float(raw.replace(",", ""))
        mult = (m.group("mult") or "").strip().lower()
        v *= {"million": 1e6, "thousand": 1e3}.get(mult, 1)
        # the qualifier must sit in the same clause, i.e. after the previous figure and not across a sentence end
        window = t[max(prev_end, m.start() - 28): m.start()]
        window = re.split(r"[.;!?]\s", window)[-1]
        role = "min" if _MIN.search(window) and not (_MAX.search(window) and _MAX.search(window).start() > _MIN.search(window).start()) else ("max" if _MAX.search(window) else "")
        out.append(Figure(v, _unit(m), role, m.group(0).strip()))
        prev_end = m.end()
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def check_figures(statement: str, evidence_texts: list[str], question: str = "") -> list[dict]:
    """A figure in a sentence must appear in the evidence that sentence cites (any evidence if it cites none) with the SAME unit, and must not
    be given the opposite role (minimum vs maximum). Figures typed by the customer are allowed."""
    marks = markers_in(statement, len(evidence_texts))
    pool_texts = [evidence_texts[m - 1] for m in marks] if marks else list(evidence_texts)
    pool = [f for t in pool_texts for f in figures_in(t)]
    q_vals = [f.value for f in figures_in(question)]
    problems: list[dict] = []
    for f in figures_in(statement):
        if any(_same(f.value, v) for v in q_vals):
            continue
        same_value = [p for p in pool if _same(p.value, f.value)]
        if not same_value:
            continue                       # "figure not in evidence" is reported by the existing number checks
        unit_ok = [p for p in same_value if not f.unit or not p.unit or p.unit == f.unit]
        if not unit_ok:
            problems.append(dict(code="figure_unit_mismatch", detail=f"{f.text!r} is written with unit {f.unit or 'none'} but the evidence has {', '.join(sorted({p.unit or 'none' for p in same_value}))} (sentence: {statement[:70]!r})"))
            continue
        if f.role and not any(not p.role or p.role == f.role for p in unit_ok):
            problems.append(dict(code="figure_qualifier_mismatch", detail=f"{f.text!r} is called a {f.role}imum but the evidence gives it as the {'max' if f.role == 'min' else 'min'}imum (sentence: {statement[:70]!r})"))
    return problems


# ----------------------------------------------------------------------------------------------- support (is the sentence really in the evidence?)
_STOP = set("""a an the of for to is are was were be been being in on at by with and or if it its this that these those as from than then so such
you your yours we our us i my me can could would will shall may might should do does did not no also any all each every which who whom whose what when
where how why there here has have had having into over under about per more most other up down out off only just very too s
version says say said document documents according stated states state page pages kfs key facts statement""".split())
_SYN = {"instalments": "instalment", "installment": "instalment", "installments": "instalment", "payments": "payment", "fees": "fee", "charges": "fee",
        "charge": "fee", "rates": "rate", "loans": "loan", "months": "month", "days": "day", "years": "year", "customers": "customer",
        "products": "product", "drop": "fall", "decrease": "fall", "increase": "rise", "rises": "rise", "rising": "rise", "falls": "fall",
        "dropped": "fall", "cheaper": "fall", "lower": "fall", "higher": "rise", "miss": "late", "missed": "late", "overdue": "late",
        "delay": "late", "delayed": "late", "settle": "settlement", "repay": "repayment", "repaid": "repayment", "approved": "approve",
        "employer": "employer", "employers": "employer", "salary": "salary", "salaries": "salary", "income": "salary"}


_STEMS = ("cancel", "appli", "settl", "repay", "instal", "disburs", "approv", "employ", "eligib", "guarant")


def content_words(text: str) -> set[str]:
    t = re.sub(r"\[\d+\]", " ", text.lower())
    words = re.findall(r"[a-z][a-z'-]*|\d+(?:[.,]\d+)*", t)
    out = set()
    for w in words:
        w = w.strip("'-")
        if not w or w in _STOP:
            continue
        w = _SYN.get(w, w)
        if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        for stem in _STEMS:            # cancelled / cancellation, applies / applicable ... are the same word for this test
            if w.startswith(stem):
                w = stem
                break
        out.add(w)
    return out


# Common Roman-Hindi (Hinglish) words. A reply written this way cannot share English words with the English evidence, so a word-overlap test would
# wrongly remove every such sentence. Figures are still checked against the evidence (check_figures / unsupported_number), and citations are still required.
_ROMAN_HINDI = set("hai hain hoga hogi hota hoti tha thi aur ke ki ka ko mein me se par nahi nahin kya aap aapke aapka aapki liye bhi toh to kitna kitni kitne lagta lagti lagega batayi bataya batao diya gayi gaya hoon main mera meri hum yeh ye woh wo agar ya sirf jab tak".split())


def is_english_like(text: str) -> bool:
    """False for non-Latin scripts and for Roman-Hindi sentences; True otherwise (English is the default)."""
    letters = re.findall(r"[^\W\d_]", text)
    if letters and sum(1 for c in letters if c.isascii()) / len(letters) < 0.5:
        return False
    toks = set(re.findall(r"[a-z]+", text.lower()))
    return len(toks & _ROMAN_HINDI) < 2


def support_of(statement: str, evidence_text: str) -> float:
    """Share (0..1) of the sentence's content words that appear in the evidence text. Words the customer's question supplies are not counted here.
    A sentence that is not written in English is not judged by word overlap (returns 1.0); its figures are still checked elsewhere."""
    words = content_words(statement)
    if not words or not is_english_like(statement):
        return 1.0
    ev = content_words(evidence_text)
    return len(words & ev) / len(words)


MIN_SUPPORT = 0.5


def best_span(statement: str, evidence_text: str) -> str:
    """The part of the evidence (one table cell / clause / sentence) that best matches the sentence: the source span shown with a citation."""
    pieces = [p.strip() for p in re.split(r"\s\|\s|(?<=[.!?])\s+|\s(?=Note:)", evidence_text) if p.strip()]
    if not pieces:
        return evidence_text.strip()[:200]
    words = content_words(statement)
    best = max(pieces, key=lambda p: (len(words & content_words(p)), -len(p)))
    return best[:300]


# ----------------------------------------------------------------------------------------------- universal-applicability claims
_UNIVERSAL = [re.compile(p, I) for p in (
    r"\b(this|the)\s+(rule|fee|condition|requirement|term|policy)\s+(applies|applicable|is\s+valid|holds)\b",
    r"\bapplies?\s+(to|for)\s+(all|every|any|each)\b",
    r"\b(for|to|across)\s+all\s+(fab\s+)?(personal\s+)?(loan\s+)?(customers|products|borrowers|applicants|cases)\b",
    r"\ball\s+(fab\s+)?(personal\s+)?loan\s+(customers|products)\b",
    r"\b(products|customers|borrowers)\s+generally\b",
    r"\bevery\s+(customer|product|borrower|loan)\b",
    r"\bregardless\s+of\b",
    r"\bin\s+all\s+cases\b",
    r"\bno\s+exceptions?\b",
)]
_UNIVERSAL_WORD = re.compile(r"\b(all|every|each|any|both|generally|regardless|everyone|always)\b", I)


def universal_claim(statement: str, evidence_texts: list[str]) -> str | None:
    """Returns the offending phrase if the sentence says a rule applies to everyone/every product and the cited evidence does not use such a word.
    The KFS fee table has no product column, so 'applies to all products' is NOT stated there (it is a sponsor question), and must not be said."""
    s = _MARK.sub(" ", statement)
    for rx in _UNIVERSAL:
        m = rx.search(s)
        if m:
            marks = markers_in(statement, len(evidence_texts))
            pool = [evidence_texts[k - 1] for k in marks] if marks else list(evidence_texts)
            if not any(_UNIVERSAL_WORD.search(t) for t in pool):
                return m.group(0)
    return None


# ----------------------------------------------------------------------------------------------- guarantee / promise language
_DENY_BEFORE = r"(?:cannot|can[’']?t|can\s+not|unable\s+to|not\s+able\s+to|do\s+not|does\s+not|did\s+not|don[’']?t|doesn[’']?t|never|no\s+way\s+to|not)\s+(?:\w+\s+){0,2}$"
_PROMISE = [
    (re.compile(r"\b(we|fab|the\s+bank|bank|i)\s+(?:will\s+|can\s+|do\s+|hereby\s+)?(guarantee[sd]?|promise[sd]?)\b", I), True),     # needs a denial right before the verb
    (re.compile(r"\b(?:is|are|will\s+be|be|remain|remains|stays?)\s+(?:fully\s+|always\s+|absolutely\s+|100%\s+)?guaranteed\b", I), False),   # any denial in the sentence counts
    (re.compile(r"\bguaranteed\s+(?:rate|approval|loan|amount|offer|return)\b", I), False),
    (re.compile(r"\byour\s+(?:interest\s+)?rate\s+(?:is|will\s+be|stays?|remains?)\b", I), False),
    (re.compile(r"\byou\s+will\s+(?:get|receive|pay|be\s+charged)\s+(?:a\s+)?(?:rate|interest)\b", I), False),
    (re.compile(r"\b(?:rate|rates|interest)\s+(?:will|would|can)\s+never\s+(?:increase|rise|go\s+up)\b", I), False),
    (re.compile(r"\b(?:rate|rates)\s+(?:won[’']?t|will\s+not)\s+(?:increase|rise|go\s+up)\b", I), False),
]
_DENIAL_IN_SENTENCE = re.compile(r"\b(cannot|can[’']?t|can\s+not|unable|not|no|never|isn[’']?t|aren[’']?t|won[’']?t|without|neither|nor)\b|n[’']t\b", I)
_ABOUT_CLAIM = re.compile(r"\b(guarantee|promise|assurance)\s+(that|of|about)\b|\bwhether\b|\bif\s+(the|your)\s+rate\b", I)


def guarantee_claims(answer: str) -> list[str]:
    """Phrases in which the ANSWER itself promises or guarantees something. Saying that a guarantee cannot be given, or that rates are NOT
    guaranteed (what the KFS says), is allowed. Each sentence is judged on its own."""
    found: list[str] = []
    for st in split_statements(answer):
        s = _MARK.sub(" ", st)
        for rx, needs_adjacent_denial in _PROMISE:
            for m in rx.finditer(s):
                if needs_adjacent_denial:
                    # "we guarantee": only a negation right before the verb ("we cannot guarantee") makes it a refusal to promise
                    if re.search(_DENY_BEFORE, s[max(0, m.start() - 30): m.start()] + m.group(1) + " ", I) or re.search(_DENY_BEFORE, s[max(0, m.start() - 30): m.start(2)], I):
                        continue
                    found.append(m.group(0))
                else:
                    # a denial must come from the REST of the sentence: "never" inside "will never increase" is part of the promise itself
                    rest = s[:m.start()] + " " + s[m.end():]
                    if "guaranteed" in rx.pattern:
                        # "is not guaranteed" / "cannot be guaranteed" deny it, but "is guaranteed NOT to rise" is a promise: only a denial BEFORE the word counts
                        rest = s[:m.start()]
                    if _DENIAL_IN_SENTENCE.search(rest) or _ABOUT_CLAIM.search(s):
                        continue
                    found.append(m.group(0))
    return found


# ----------------------------------------------------------------------------------------------- the screen used by the pipeline
@dataclass
class Screened:
    text: str
    removed: list[dict]             # sentences taken out, with the reason (logged, never shown to the customer)
    kept_support: dict[int, tuple[int, float]]   # statement index -> (evidence number, support) for the sentences that stayed
    repaired: list = field(default_factory=list)  # sentences whose citation was pointed at the evidence item that really supports them


# "The KFS does not mention X" is about ABSENCE: by nature it shares few words with the evidence, so it is not judged by overlap.
_ABSENCE = re.compile(r"\b(not\s+(stated|mentioned|specified|covered|provided|listed|included|given|available)|does\s+not\s+(state|say|mention|specify|contain|cover|provide|list|include)|no\s+(information|mention)|is\s+silent)\b", I)
# Commentary about the scope of a rule ("This rule applies to ...") adds nothing the cited sentence has not already said with the product, customer
# group and condition copied from the evidence, and it is where invented scope claims come from. It is always removed.
_SCOPE_COMMENTARY = re.compile(r"\b(this|the)\s+(rule|fee|condition|requirement|term|policy|limit)\s+(applies|applicable|is\s+valid|holds)\b", I)
PRUNE_BELOW = 0.2
FIGURE_CREDIT = 0.25       # added to a sentence's support when it quotes a figure that its cited evidence contains
REPAIR_SUPPORT = 0.6      # another evidence item must support at least this share of a sentence's content before a citation is moved to it


_ILLUSTRATION_WORD = re.compile(r"\b(illustrat\w*|example|for\s+instance|indicative|emi)\b", I)


def _is_illustration(evidence_text: str) -> bool:
    return evidence_text.lstrip().lower().startswith("illustrative")


def _shares_figure(statement: str, evidence_text: str) -> bool:
    ev = [f.value for f in figures_in(evidence_text)]
    return any(_same(f.value, v) for f in figures_in(statement) for v in ev)


def screen_sentences(draft: str, evidence_texts: list[str], question: str = "") -> Screened:
    """Remove what the evidence does not support, and make each remaining citation point at what really supports its sentence.
      * a sentence that comments on a rule's scope ("This rule applies to ...") is removed;
      * a sentence that makes a universal-applicability claim the cited evidence does not make is removed;
      * a sentence whose cited evidence (all items it cites, together) shares too little content with it is removed
        ("not stated / not mentioned" sentences are exempt: they describe an absence);
      * in a sentence that cites several items, a citation that contributes neither words nor a figure is dropped;
      * a citation that sat on a removed sentence is moved to the unmarked sentence it supports, so the good sentence is not left without a source.
    Sentences with no citation are left to the existing citation rules."""
    n = len(evidence_texts)
    kept: list[str] = []
    removed: list[dict] = []
    repaired: list[dict] = []
    orphan_marks: list[int] = []
    for st in split_statements(draft):
        marks = markers_in(st, n)
        if _SCOPE_COMMENTARY.search(_MARK.sub(" ", st)):
            removed.append(dict(code="scope_commentary", detail=_SCOPE_COMMENTARY.search(st).group(0), sentence=st[:120]))
            orphan_marks += marks
            continue
        phrase = universal_claim(st, evidence_texts)
        if phrase:
            removed.append(dict(code="unsupported_universal_claim", detail=phrase, sentence=st[:120]))
            orphan_marks += marks
            continue
        # The page-4 rows are ILLUSTRATIONS ("tied to no product column, never to be quoted as a product rate", fab/facts.py). A sentence that rests only on
        # them may say what the illustration shows, but not state a rule or a consequence (found in a real run: "Missing a payment can also extend the
        # loan's duration ..." was cited to an illustration row; word overlap could not catch it because it reuses ordinary loan words).
        if marks and all(_is_illustration(evidence_texts[m - 1]) for m in marks) and not _ILLUSTRATION_WORD.search(_MARK.sub(" ", st) + " " + question):
            removed.append(dict(code="illustration_used_as_rule", detail=f"cites only illustration evidence {marks}", sentence=st[:120]))
            continue
        if marks:
            union = " ".join(evidence_texts[m - 1] for m in marks)
            sup = support_of(st, union)
            if _shares_figure(st, union):
                sup = min(1.0, sup + FIGURE_CREDIT)      # the sentence quotes a figure the cited evidence really contains (units/roles are checked separately)
            if sup < MIN_SUPPORT and len(content_words(st)) >= 4 and not _ABSENCE.search(st):
                # Wrong evidence number, right content? Point the citation at the evidence item that really says it (found in real logs: a true
                # sentence about what the rate depends on was cited to the wrong item). If NO item supports it, it is invented: remove it.
                alt = max(range(1, n + 1), key=lambda k: support_of(st, evidence_texts[k - 1]))
                alt_sup = support_of(st, evidence_texts[alt - 1])
                if alt_sup >= REPAIR_SUPPORT:
                    st = re.sub(r"\s*(\[\d+\])+", "", st).rstrip() + f" [{alt}]"
                    repaired.append(dict(code="citation_repaired", detail=f"cited {marks} (support {sup:.2f}); evidence [{alt}] supports it ({alt_sup:.2f})", sentence=st[:120]))
                    kept.append(st)
                    continue
                removed.append(dict(code="sentence_not_supported_by_cited_evidence", detail=f"support {sup:.2f} for evidence {marks}", sentence=st[:120]))
                orphan_marks += marks
                continue
            if len(marks) > 1:
                # Keep the best-supporting citation, and keep another one only if it adds something: words of the sentence, or a figure, that the best
                # one does not already cover (found in a real run: a correct page-3 sentence also carried a page-1 citation that said none of it).
                best = max(marks, key=lambda m: (support_of(st, evidence_texts[m - 1]), _shares_figure(st, evidence_texts[m - 1])))
                covered = content_words(st) & content_words(evidence_texts[best - 1])
                best_figs = {f.value for f in figures_in(evidence_texts[best - 1])}
                useful = [best] + [m for m in marks if m != best and (
                    len((content_words(st) & content_words(evidence_texts[m - 1])) - covered) >= 2
                    or any(f.value not in best_figs and any(_same(f.value, g.value) for g in figures_in(evidence_texts[m - 1])) for f in figures_in(st)))]
                if set(useful) != set(marks):
                    st = re.sub(r"\s?\[(\d+)\]", lambda m: m.group(0) if int(m.group(1)) in useful else "", st)
        kept.append(st)

    if orphan_marks:
        for i, st in enumerate(kept):
            if markers_in(st, n) or _ABSENCE.search(st) or len(content_words(st)) < 3:
                continue
            for m in dict.fromkeys(orphan_marks):
                if support_of(st, evidence_texts[m - 1]) >= MIN_SUPPORT:
                    kept[i] = f"{st} [{m}]"
                    break

    support = {i: (markers_in(st, n)[0], support_of(st, evidence_texts[markers_in(st, n)[0] - 1])) for i, st in enumerate(kept) if markers_in(st, n)}
    multiline = any("\n" in s or s.lstrip().startswith(("-", "•", "*")) for s in kept)
    return Screened("\n".join(kept) if multiline else " ".join(kept), removed, support)
