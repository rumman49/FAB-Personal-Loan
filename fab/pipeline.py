"""The answer pipeline. It only wires pieces together; every piece is replaceable (router, retriever, LLM are passed in).

  question -> safety rules -> router -> retriever -> covered? -> [facts verified?] -> LLM -> guardrails + citation check -> answer + Source line -> log

A draft answer that breaks any guardrail or citation rule is NEVER shown: the customer gets a safe hand-over and the draft goes only to the log.
Statuses: ANSWERED, NOT_STATED (the model says the KFS is silent, no figures), SAFETY, REFUSED, OUT_OF_SCOPE, NOT_COVERED, GUARDRAIL_BLOCKED, CITATION_BLOCKED, LLM_UNAVAILABLE, FACTS_NOT_VERIFIED.

Nothing is sent to the LLM unless the question is in scope, evidence was retrieved and covers it, and (if switched on) the fact table is verified.
"""
from __future__ import annotations

import datetime
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import citations, config, evidence_check, safety
from .guardrails import FactIndex, check_answer, numbers_in
from .llm import LLM, LLMError
from .products import NAMES, detect_products
from .prompts import system_prompt, user_prompt
from .retrieval import Retriever
from .scope import KFS_SCOPE, Scope

NOT_STATED_RE = re.compile(r"\bnot\s+stated\s+in\s+the\s+(key\s+facts\s+statement|supplied\s+document)", re.IGNORECASE)
NOT_COVERED_TEXT = "This is not stated in the Key Facts Statement I have, so I can't answer it. Please ask the bank."
BLOCKED_TEXT = "I couldn't produce a checked answer to this question. Please ask the bank."
UNVERIFIED_TEXT = "I can't release figures yet: the fact table behind my answers has not been independently verified. Please ask the bank."
RETRYABLE = ("CITATION_BLOCKED", "GUARDRAIL_BLOCKED")
RETRY_HINTS = {
    "no_citation": "Put the evidence number in square brackets, like [1], after each sentence that states something from the evidence.",
    "citation_out_of_range": "Cite only the evidence numbers that were given.",
    "page_not_in_evidence": "Do not name page numbers yourself; cite only with evidence numbers like [1].",
    "unsupported_number": "Use only figures that are printed in the evidence, exactly as printed. Do not calculate, round or combine figures; if the customer asks for a calculated amount, give the printed rate, minimum and maximum and say the bank confirms the exact amount.",
    "number_not_in_cited_evidence": "Use only figures that are printed in the evidence item you cite, exactly as printed. Do not calculate or combine figures; if the customer asks for a calculated amount, give the printed rate, minimum and maximum and say the bank confirms the exact amount.",
    "figure_unit_mismatch": "Keep each figure's unit exactly as printed (AED, %, months, days).",
    "figure_qualifier_mismatch": "A minimum must stay a minimum and a maximum must stay a maximum, exactly as printed.",
    "wrong_product_figure": "Do not give one product's figure for another product.",
    "guaranteed_rate_claim": "Do not promise or guarantee anything; you may say that the Key Facts Statement does not guarantee it.",
    "other": "Follow every rule in the instructions and use only the evidence.",
}
UNVERIFIED_NOTICE = "Figures come from a draft fact table that has not been independently verified (second-person review is pending)."


@dataclass
class Route:
    answer_kind: str | None            # POLICY | PROCESS | PRODUCT_TERMS | ILLUSTRATE | HANDOFF | None (unknown)
    intent: str | None
    products: list[str]                # KFS product ids NAMED in the question; [] = unspecified (never guessed)
    method: str
    confidence: float | None = None


class Router(Protocol):
    def route(self, question: str) -> Route: ...


class NullRouter:
    """For uploaded documents: the intent and product classifiers were built for the KFS, so they are not used. Nothing is guessed."""

    def route(self, question: str) -> Route:
        return Route(None, None, [], "none (uploaded documents)")


class ProductNameRouter:
    """Fallback router: answer kind and intent unknown, products only if the KFS names appear in the question."""

    def route(self, question: str) -> Route:
        return Route(None, None, detect_products(question), "product-name-detector")


@dataclass
class Answer:
    status: str
    text: str
    route: Route | None = None
    sources: list[citations.Citation] = field(default_factory=list)
    reason: str = ""                       # why it was refused, blocked or handed over (short code)
    violations: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    facts_status: str = ""
    notice: str = ""
    seconds: float = 0.0
    model: str = ""
    scope: str = "kfs"
    documents: tuple = ()
    evidence: list = field(default_factory=list)   # [{n, page, document_id}]: which page each evidence number [n] in the answer stands for
    session_id: str | None = None                  # set by the assistant when the question belonged to a conversation
    turn: int | None = None
    retrieved: list = field(default_factory=list)  # [{n, chunk_id, page, document_id, text}]: everything retrieval returned for this question (internal: stored as evidence + trace, never in to_dict)

    def to_dict(self) -> dict:
        r = self.route
        products = r.products if r else []
        return dict(
            answer=self.text, status=self.status, refusal_reason=self.reason or None,
            citations=[dict(document=c.document_title, version=c.version, page=c.page, text=str(c), document_id=c.document_id, quote=c.quote, locator=c.locator or None) for c in self.sources],
            product=dict(ids=products, names=[NAMES[p] for p in products], specified=bool(products)),
            intent=r.intent if r else None, answer_kind=r.answer_kind if r else None,
            router=dict(method=r.method, confidence=r.confidence) if r else None,
            facts_status=self.facts_status, notice=self.notice, warnings=self.warnings, flags=self.flags,
            violations=[v["code"] for v in self.violations], model=self.model or None, seconds=round(self.seconds, 3),
            scope=self.scope, documents=list(self.documents), evidence=list(self.evidence), session_id=self.session_id, turn=self.turn)


def _log(path: Path | None, question: str, a: Answer, draft: str = "", evidence_ids: list[str] | None = None) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = dict(time=datetime.datetime.now().isoformat(timespec="seconds"), question=question, status=a.status, reason=a.reason, answer=a.text,
               route=a.route.__dict__ if a.route else None, violations=a.violations, warnings=a.warnings, flags=a.flags,
               facts_status=a.facts_status, evidence=evidence_ids or [], draft=draft, model=a.model, seconds=round(a.seconds, 3), scope=a.scope,
               documents=[d["document_id"] for d in a.documents])
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def clean_question(q: str) -> str:
    """Stray punctuation or spaces typed before a question (\". If I borrow ...\") must not change how it is routed, searched or answered.
    Seen in a real test: a leading '. ' changed nothing in meaning but reordered the evidence, and the same question was answered 2 times in 5."""
    stripped = re.sub(r"^[^\w\"'(]+", "", q.strip())
    return re.sub(r"\s+", " ", stripped).strip() or q.strip()      # a question made only of punctuation is left as typed


def answer_question(question: str, *, router: Router, retriever: Retriever, llm: LLM, index: FactIndex,
                    allowed_contacts: set[str] | None = None, log_path: Path | None = None, k: int = 5, max_words: int = 150,
                    require_verified: bool = False, scope: Scope = KFS_SCOPE) -> Answer:
    t0 = time.perf_counter()
    model = getattr(llm, "name", "")
    evidence_map: list[dict] = []
    retrieved: list[dict] = []
    raw_question, question = question, clean_question(question)      # the log keeps what the customer typed; everything else uses the clean text

    def done(a: Answer, draft: str = "", ev_ids=None) -> Answer:
        a.seconds = time.perf_counter() - t0
        a.facts_status = scope.facts_status or index.status
        a.scope, a.documents = scope.name, scope.documents
        a.retrieved = list(retrieved)
        if a.status in ("ANSWERED", "NOT_STATED"):
            a.evidence = list(evidence_map)
        if a.status == "ANSWERED":
            if scope.notice:
                a.notice = scope.notice
            elif index.status != "VERIFIED":
                a.notice = UNVERIFIED_NOTICE
        _log(log_path, raw_question, a, draft, ev_ids)
        return a

    s = safety.classify(question, scope=scope.safety_scope)
    if s.action != "OK":
        status = {"SAFETY": "SAFETY", "REFUSE": "REFUSED", "OUT_OF_SCOPE": "OUT_OF_SCOPE"}[s.action]
        flags = ["sponsor_text_missing"] if s.sponsor_text_missing else []
        return done(Answer(status, s.reply, reason=s.rule, flags=flags))

    route = router.route(question)
    res = retriever.search(question, k, route.products)
    ev_ids = [e.chunk_id for e in res.evidence]
    retrieved = [dict(n=i, chunk_id=e.chunk_id, page=e.page, document_id=e.document_id, text=e.text[:2000]) for i, e in enumerate(res.evidence, 1)]
    if not res.covered or not res.evidence:
        return done(Answer("NOT_COVERED", scope.not_covered_text, route, reason="no_evidence" if not res.evidence else "retriever_says_not_covered"), ev_ids=ev_ids)
    pages = [e.page for e in res.evidence]

    warnings: list[dict] = []
    if scope.name == "kfs" and route.products and not any(set(route.products) & set(e.products) for e in res.evidence):
        warnings.append(dict(code="retrieval_product_mismatch", detail=f"the question names {route.products} but the best evidence sits under {sorted({p for e in res.evidence for p in e.products})}"))

    if require_verified and (scope.name != "kfs" or index.status != "VERIFIED"):      # uploaded documents are never verified
        return done(Answer("FACTS_NOT_VERIFIED", scope.unverified_text, route, reason="facts_not_verified", warnings=warnings), ev_ids=ev_ids)

    sys_prompt = system_prompt(route.answer_kind, scope)
    usr_prompt = user_prompt(question, res.evidence, route.products, scope)
    ev_texts = [e.text for e in res.evidence]
    evidence_map = [dict(n=i, page=e.page, document_id=e.document_id, locator=e.locator, version=e.document_version, ocr=e.ocr) for i, e in enumerate(res.evidence, 1)]
    q_numbers = set(numbers_in(question))

    def judge(raw: str) -> tuple[Answer, str]:
        """Everything that happens to ONE draft: clean-up, sentence screen, guardrails, citation checks, Source line. Returns the answer
        (blocked or not) and the cleaned draft for the log. The same checks run again on a retried draft, never a weaker version."""
        warns = list(warnings)
        draft = cleaned = citations.normalise_draft(raw)
        # Sentence screen: a sentence the cited evidence does not support, or that claims a rule applies to "all products/customers" without the KFS
        # saying so, is REMOVED before anything else is checked. The removed sentences are kept only in the log (warnings carry the reason).
        screened = evidence_check.screen_sentences(draft, ev_texts, question)
        for r in screened.removed:
            warns.append(dict(code="sentence_removed:" + r["code"], detail=f"{r['detail']} | {r['sentence']}"))
        for r in screened.repaired:
            warns.append(dict(code="citation_repaired", detail=f"{r['detail']} | {r['sentence']}"))
        if screened.removed or screened.repaired:
            draft = screened.text
            if not draft.strip():
                # Nothing survives. Let the specific validators name the reason if they can; otherwise say why in one code. Either way: blocked.
                gv = check_answer(cleaned, index, question=question, max_words=max_words, allowed_contacts=allowed_contacts, check_facts=scope.check_facts, evidence_texts=ev_texts).violations
                if gv:
                    return Answer("GUARDRAIL_BLOCKED", BLOCKED_TEXT, route, reason=gv[0]["code"], violations=gv, warnings=warns, model=model), cleaned
                vs = citations.validate(cleaned, pages) + citations.validate_support(cleaned, ev_texts, question)
                vs = vs or [dict(code="no_supported_sentence", detail="every sentence was unsupported by its cited evidence or claimed more than the evidence says")]
                return Answer("CITATION_BLOCKED", BLOCKED_TEXT, route, reason=vs[0]["code"], violations=vs, warnings=warns, model=model), cleaned
        g = check_answer(draft, index, question=question, max_words=max_words, allowed_contacts=allowed_contacts, check_facts=scope.check_facts, evidence_texts=ev_texts)
        warns += g.warnings
        if not g.passed:
            return Answer("GUARDRAIL_BLOCKED", BLOCKED_TEXT, route, reason=g.violations[0]["code"], violations=g.violations, warnings=warns, model=model), cleaned
        # A figure the CUSTOMER typed ("If I borrow AED 100,000 ...") does not make a "not stated" answer a figure-bearing answer.
        own_figures = [n for n in numbers_in(draft) if n not in q_numbers]
        if NOT_STATED_RE.search(draft) and not citations.used_markers(draft) and not own_figures:
            # The model says the KFS is silent and states no figure of its own: the right answer for part payment, VAT and similar questions (criterion C7).
            return Answer("NOT_STATED", draft, route, reason="not_stated_in_kfs", warnings=warns, model=model, evidence=evidence_map), cleaned
        c = citations.validate(draft, pages) + citations.validate_support(draft, ev_texts, question)
        if c:
            return Answer("CITATION_BLOCKED", BLOCKED_TEXT, route, reason=c[0]["code"], violations=c, warnings=warns, model=model), cleaned
        if scope.name != "kfs":
            cites = citations.evidence_citations(draft, res.evidence)
            text = draft.rstrip() + "\n" + citations.source_line_docs(cites)
            return Answer("ANSWERED", text, route, sources=cites, warnings=warns, model=model, evidence=evidence_map), cleaned
        cited = citations.pages_cited(draft, pages)
        text = draft.rstrip() + "\n" + citations.source_line(cited)
        return Answer("ANSWERED", text, route, sources=citations.span_citations(draft, res.evidence), warnings=warns, model=model, evidence=evidence_map), cleaned

    try:
        raw1 = llm.generate(sys_prompt, usr_prompt)
    except LLMError as e:
        return done(Answer("LLM_UNAVAILABLE", BLOCKED_TEXT, route, reason=getattr(e, "reason", "provider_error"), warnings=warnings, flags=[str(e)[:120]], model=model), ev_ids=ev_ids)
    answer, shown = judge(raw1)

    # ONE bounded retry. A blocked draft is regenerated once with the reasons in plain words; the new draft goes through exactly the same checks.
    # If it is blocked again the customer gets the safe hand-over. The rejected draft is only logged, never shown.
    if answer.status in RETRYABLE and getattr(llm, "retry_blocked", True):
        hints = " ".join(dict.fromkeys(RETRY_HINTS.get(v["code"], RETRY_HINTS["other"]) for v in answer.violations))
        try:
            raw2 = llm.generate(sys_prompt, usr_prompt + "\n\nYour previous answer was rejected by an automatic check. " + hints + " Write a new answer that follows every rule.")
        except LLMError:
            pass
        else:
            second, shown2 = judge(raw2)
            answer.seconds = time.perf_counter() - t0
            first_status = answer.status
            _log(log_path, question, answer, shown, ev_ids)                 # the first, rejected attempt is logged on its own
            if second.status in ("ANSWERED", "NOT_STATED"):
                second.warnings.append(dict(code="answered_after_retry", detail=f"the first draft was blocked ({answer.reason}); the second passed every check"))
                answer, shown = second, shown2
            else:
                answer.warnings.append(dict(code="retry_also_blocked", detail=f"first {first_status}/{answer.reason}; second {second.status}/{second.reason}"))
    return done(answer, shown, ev_ids)
