"""Builds the whole assistant from its parts and exposes ask() and health(). Used by the CLI (fab/cli.py) and the API (fab/api.py).

Parts (each replaceable): safety rules -> router (TF-IDF + logistic regression CANDIDATE, or rules, or none) -> e5 retriever -> fact table
(UNVERIFIED draft) -> Groq answer model -> guardrails + citation check.

Settings come from environment variables so nothing is hard-coded:
  FAB_ROUTER=tfidf|rules|none      (default tfidf)
  FAB_REQUIRE_VERIFIED_FACTS=1     refuse to release answers while the fact table is unverified (default 0, because nothing is verified yet)
  FAB_GROQ_MODEL, GROQ_API_KEY     see fab/llm.py
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import config, safety
from .facts import build_rows
from .guardrails import FactIndex, kfs_contacts
from .llm import LLM, GroqLLM, load_env
from .library import BUILTIN_ID, DocumentLibrary, DocumentRetriever, E5Embedder, LibraryError
from .conversation import prepare
from .memory import SessionStore, valid_session_id
from .language import FORCE_LANG
from .localize import LanguageLLM, LanguageRouter, localize
from .pipeline import Answer, NullRouter, ProductNameRouter, Route, Router, _log, answer_question
from .scope import documents_scope

MAX_QUESTION_CHARS = 500


@dataclass
class Settings:
    router: str = field(default_factory=lambda: os.environ.get("FAB_ROUTER", "tfidf"))
    require_verified: bool = field(default_factory=lambda: os.environ.get("FAB_REQUIRE_VERIFIED_FACTS", "0") == "1")
    k: int = 5
    log_path: Path = config.ROOT / "logs" / "requests.jsonl"
    # Retrieval v2 switches (docs/ARCHITECTURE.md). Defaults keep the behaviour that was measured and approved until the benchmark says otherwise.
    kfs_retriever: str = field(default_factory=lambda: os.environ.get("FAB_RETRIEVER", "hybrid"))       # hybrid (existing KFS hybrid) | e5 | rag (retrieval v2)
    doc_retriever: str = field(default_factory=lambda: os.environ.get("FAB_DOC_RETRIEVER", "dense"))    # dense (library v1) | rag (retrieval v2)
    reranker: str = field(default_factory=lambda: os.environ.get("FAB_RERANKER", "none"))               # none | mmarco-mminilm | bge-m3 (any CrossEncoder id)
    min_rerank_score: float | None = field(default_factory=lambda: float(os.environ["FAB_RERANK_MIN"]) if os.environ.get("FAB_RERANK_MIN") else None)


ROUTER_NOTE = {
    "tfidf": "TF-IDF + logistic regression: a CANDIDATE. 100% on the dataset's persona/typo test groups, but the dataset has only 26 distinct questions, so it is NOT proven on new wording or on independent questions.",
    "rules": "hand-written rules: a candidate; fails on typos (87.6% on informal test rows).",
    "none": "no router: answer kind and intent unknown; only KFS product names in the question are detected.",
}


def build_router(name: str) -> tuple[Router, str, str]:
    """Returns (router, name actually used, note). Falls back honestly if the training data is missing."""
    if name == "none":
        return ProductNameRouter(), "none", ROUTER_NOTE["none"]
    from .router import RuleRouter, TfidfRouter
    if name == "tfidf":
        try:
            from .router_eval import load
            g = load()
            r = TfidfRouter().fit([x[0] for x in g["train"]], [x[1] for x in g["train"]])
            return r, "tfidf", ROUTER_NOTE["tfidf"]
        except (OSError, KeyError):
            return RuleRouter(), "rules", "the training data for the TF-IDF router was not found, so the rule router is used. " + ROUTER_NOTE["rules"]
    if name == "rules":
        return RuleRouter(), "rules", ROUTER_NOTE["rules"]
    raise ValueError(f"FAB_ROUTER must be tfidf, rules or none, not {name!r}")


class Assistant:
    def __init__(self, router: Router, retriever, llm: LLM, index: FactIndex, contacts: set[str], settings: Settings,
                 router_name: str = "custom", router_note: str = "", retriever_name: str = "custom", library: DocumentLibrary | None = None,
                 memory: SessionStore | None = None):
        self.library = library
        self.memory = memory or SessionStore(":memory:")        # build_assistant() passes the persistent one; a bare Assistant (tests) keeps sessions in memory only
        self.router, self.retriever, self.llm, self.index, self.contacts = router, retriever, llm, index, contacts
        self.settings, self.router_name, self.router_note, self.retriever_name = settings, router_name, router_note, retriever_name

    def rag_config(self):
        from .rag.types import RagConfig
        return RagConfig(rerank=self.settings.reranker != "none", corrective=True, min_rerank_score=self.settings.min_rerank_score)

    def reranker_obj(self):
        if self.settings.reranker == "none":
            return None
        if getattr(self, "_reranker", None) is None:
            from .rag.rerank import CrossEncoderReranker
            self._reranker = CrossEncoderReranker(self.settings.reranker)
        return self._reranker

    def ask(self, question: str, document_ids: list[str] | None = None, history: list[dict] | None = None, version: str | None = None,
            effective_on: str | None = None, session_id: str | None = None) -> Answer:
        """No document_ids = the built-in FAB KFS, exactly as before. With ids = only those uploaded documents are searched and cited.
        `session_id` = the conversation. Its earlier customer questions come from the server-side memory (saved in SQLite, so they survive a refresh and a restart);
        the client `history` is only used when the server has nothing saved for that session (an old client, or a lost database).
        The context is the customer's OWN earlier words: it only helps understand a follow-up. Answers still come only from freshly retrieved KFS evidence."""
        q = (question or "").strip()
        if not q:
            raise ValueError("Please type a question.")
        if len(q) > MAX_QUESTION_CHARS:
            raise ValueError(f"The question is too long ({len(q)} characters; the limit is {MAX_QUESTION_CHARS}).")
        if session_id is not None and not valid_session_id(session_id):
            raise ValueError("session_id must be 8 to 64 letters, digits, '-' or '_'.")
        ids = list(dict.fromkeys(document_ids or []))
        if (version or effective_on) and not (ids and ids != [BUILTIN_ID]):
            raise LibraryError("filter_needs_documents", "version and effective_on can only be used together with document_ids (uploaded documents).", 400)
        turns = summary = None
        if session_id:
            ctx = self.memory.context(session_id)
            if ctx.total_turns:
                turns, summary = ctx.turns, ctx.summary_topics
        prep = prepare(q, None if turns is not None else history, allow_chat=not (ids and ids != [BUILTIN_ID]), turns=turns, summary_topics=summary)
        lang = prep.lang                                                # the language of this message (or of the conversation, for a very short one)
        if prep.kind and safety.classify(q).action == "OK":             # safety is checked FIRST: a greeting can never hide a lost-card message
            ans = Answer("CLARIFY" if prep.kind == "clarify" else "SMALLTALK", prep.reply, route=Route(None, None, [], "conversation"), reason=prep.kind)
            ans.facts_status = self.index.status
            _log(self.settings.log_path, q, ans)
            self._remember(session_id, q, prep, ans, ids, turns, summary, 0.0)
            return ans                                                  # the reply is already in the customer's language
        token = FORCE_LANG.set(lang)
        try:
            ans = self._ask_pipeline(prep.pipeline_question, ids, lang, version, effective_on)
        finally:
            FORCE_LANG.reset(token)
        self._remember(session_id, q, prep, ans, ids, turns, summary, ans.seconds)
        return ans

    def _remember(self, session_id: str | None, q: str, prep, ans: Answer, ids: list[str], turns, summary, seconds: float) -> None:
        """Save the finished turn (question, answer, evidence, debug trace) in the session. A failure to save never changes or hides the answer."""
        if not session_id:
            return
        res = prep.resolution
        ans.session_id = session_id
        kind = {"clarify": "clarify"}.get(prep.kind or "", "smalltalk" if prep.kind else (res.kind if res else "standalone"))
        trace = dict(
            session_id=session_id, scope="documents" if ids and ids != [BUILTIN_ID] else "kfs", original_question=q, language=prep.lang,
            conversation_context=dict(used=res.context_used if res and res.is_followup else [], turns_available=len(turns or []), summary=[t["text"] for t in (summary or [])]),
            followup_detection=res.trace() if res else None,
            rewritten_query=prep.pipeline_question, query_was_rewritten=prep.pipeline_question != q,
            retrieved_chunks=[dict(c, text=c["text"][:300]) for c in ans.retrieved],
            final_answer=ans.text, status=ans.status, refusal_reason=ans.reason or None,
            citations=[dict(document=c.document_title, version=c.version, page=c.page, document_id=c.document_id) for c in ans.sources],
            warnings=[w.get("code") for w in ans.warnings], seconds=round(seconds, 3), model=ans.model or None)
        try:
            ans.turn = self.memory.record_turn(
                session_id, question=q, lang=prep.lang, kind=kind, concept_ids=list(res.concept_ids) if res else [], products=list(res.products) if res else [],
                answer=ans.text, status=ans.status,
                citations=[dict(document=c.document_title, version=c.version, page=c.page, document_id=c.document_id, quote=c.quote) for c in ans.sources],
                evidence=ans.retrieved, trace=trace)
        except Exception:  # noqa: BLE001
            ans.flags = list(ans.flags) + ["memory_write_failed"]

    def _ask_pipeline(self, q: str, ids: list[str], lang: str, version: str | None = None, effective_on: str | None = None) -> Answer:
        if ids and ids != [BUILTIN_ID]:
            if BUILTIN_ID in ids:
                raise LibraryError("mixed_scope", "Asking the built-in FAB KFS together with uploaded documents in one question is not supported yet. Ask them separately.", 400)
            if self.library is None:
                raise LibraryError("library_unavailable", "The document library is not available.", 503)
            docs = [self.library.get(i) for i in ids]                  # 404 for an unknown id
            if (version or effective_on) and self.settings.doc_retriever != "rag":
                # The default dense retriever has no metadata filters. Ignoring the request would silently mix versions, so it is refused instead.
                raise LibraryError("filter_needs_rag_retriever", "Version and date filtering is only available with the retrieval v2 retriever (set FAB_DOC_RETRIEVER=rag). "
                                   "Without it the filter would be ignored and versions could be mixed, so the question was not answered.", 400)
            if self.settings.doc_retriever == "rag":                    # retrieval v2: dense + BM25 + RRF + parents + filters (+ rerank, corrective)
                from .rag.library import LibraryRagRetriever
                retriever = LibraryRagRetriever(self.library, ids, self.reranker_obj(), self.rag_config(), version=version, effective_on=effective_on)
            else:
                retriever = DocumentRetriever(self.library, ids)       # 409 if a document is still processing or failed
            contacts = set().union(*(self.library.contacts(i) for i in ids))
            return localize(answer_question(q, router=NullRouter(), retriever=retriever, llm=self.llm, index=self.index, allowed_contacts=contacts,
                                            log_path=self.settings.log_path, k=self.settings.k, require_verified=self.settings.require_verified,
                                            scope=documents_scope(docs)), lang)
        return localize(answer_question(q, router=LanguageRouter(self.router), retriever=self.retriever, llm=self.llm, index=self.index, allowed_contacts=self.contacts,
                                        log_path=self.settings.log_path, k=self.settings.k, require_verified=self.settings.require_verified), lang)

    def _library_health(self) -> dict | None:
        if self.library is None:
            return None
        docs = self.library.list()
        return dict(documents=len(docs), searchable=sum(1 for d in docs if d["searchable"]), processing=sum(1 for d in docs if d["extraction_status"] in ("QUEUED", "PROCESSING")),
                    failed=sum(1 for d in docs if d["extraction_status"] == "FAILED"), stale=sum(1 for d in docs if d["stale"]))

    def health(self) -> dict:
        warnings = []
        try:
            config.verify_pdf()
            pdf_ok = True
        except Exception as e:  # noqa: BLE001  (any failure means "do not trust")
            pdf_ok = False
            warnings.append(f"source PDF check failed: {str(e)[:120]}")
        key_ok = bool(getattr(self.llm, "configured", lambda: True)())
        if not key_ok:
            warnings.append("GROQ_API_KEY is not set: questions that need the model will get the safe fallback answer")
        if self.index.status != "VERIFIED":
            warnings.append("the fact table is an UNVERIFIED draft (second-person review pending)")
        warnings.append("Hinglish, Hindi and Arabic texts (refusals, notices, fallbacks) are AI-written and NOT reviewed by a native speaker or the bank")
        texts = safety.sponsor_texts()
        if not texts.get("lost_card_block_instruction"):
            warnings.append("the sponsor-approved lost-card/fraud instruction is missing: a neutral placeholder is used")
        return dict(status="ok" if (pdf_ok and key_ok) else "degraded", pdf_checksum_ok=pdf_ok, document=f"{config.DOC_TITLE}, {config.DOC_VERSION}",
                    facts=dict(total=len(self.index.facts), verified=sum(1 for f in self.index.facts if f["review_status"] == "VERIFIED"), status=self.index.status),
                    router=dict(name=self.router_name, note=self.router_note), retriever=dict(name=self.retriever_name, chunks=len(getattr(self.retriever, "units", []))),
                    llm=dict(provider="groq", model=getattr(self.llm, "model", None), key_configured=key_ok),
                    library=self._library_health(), require_verified_facts=self.settings.require_verified, lost_card_instruction_approved=bool(texts.get("lost_card_block_instruction")),
                    warnings=warnings)


def build_assistant(settings: Settings | None = None, *, llm: LLM | None = None, retriever=None) -> Assistant:
    """The real assistant. Loads the e5 model (about 5 s) and trains the router (about 3 s). The Groq key is only read when a question needs the model."""
    settings = settings or Settings()
    load_env()
    config.verify_pdf()                                         # stop at once if the PDF is not the expected file
    index = FactIndex(build_rows())
    reranker_obj = None
    if retriever is None and settings.kfs_retriever == "e5":
        from .retrieval_e5 import E5Retriever
        retriever = E5Retriever()
    elif retriever is None and settings.kfs_retriever == "rag":
        from .rag.kfs import build_kfs_index
        from .rag.rerank import CrossEncoderReranker
        from .rag.retriever import RagRetriever
        from .rag.types import RagConfig
        from .retrieval_e5 import E5Retriever
        e5 = E5Retriever()
        reranker_obj = CrossEncoderReranker(settings.reranker) if settings.reranker != "none" else None
        retriever = RagRetriever(build_kfs_index(e5), E5Embedder(model=e5.model), reranker_obj, RagConfig(rerank=reranker_obj is not None, min_rerank_score=settings.min_rerank_score), builtin=True)
    elif retriever is None:
        from .retrieval_hybrid import build_hybrid
        retriever = build_hybrid()                                  # e5 (unchanged) + exact-word search + query understanding (fab/query.py)
    pages = [json.loads(ln) for ln in open(config.DATA_DIR / "extraction" / "pages.jsonl", encoding="utf-8")]
    contacts = kfs_contacts(" ".join(p["text"] for p in pages))
    router, used, note = build_router(settings.router)
    library = DocumentLibrary(embedder=E5Embedder(model=getattr(retriever, "model", None)))     # shares the already-loaded e5 model
    memory = SessionStore(os.environ.get("FAB_SESSION_DB") or None)                                # data/sessions/sessions.db unless FAB_SESSION_DB says otherwise
    return Assistant(router, retriever, LanguageLLM(llm or GroqLLM()), index, contacts, settings, used, note, "e5 (intfloat/multilingual-e5-base) + BM25, query understanding, product cell -> whole row", library, memory)
