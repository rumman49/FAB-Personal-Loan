"""FastAPI backend (the future frontend talks to this and nothing else). Start:  python -m fab.cli serve   (or: uvicorn fab.api:app)

  GET  /health   is the system ready, what is configured, what is still unverified (never calls Groq, never shows the key)
  POST /ask      {"question": "..."}  ->  a structured answer (see AskResponse)
Interactive documentation is served at /docs.

The assistant (e5 model, router) is built once at start-up, not at import, so importing this module is cheap and tests can pass a fake one.
"""
from __future__ import annotations

import hmac
import os
from typing import Literal
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .api_documents import build_router
from .assistant import MAX_QUESTION_CHARS, Assistant, build_assistant
from .library import LibraryError
from .memory import new_session_id, valid_session_id


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=600)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, description="The customer's question (use no real customer data while testing).")
    document_ids: list[str] | None = Field(None, description="Omit for the built-in FAB KFS (default). Give uploaded document ids to search and cite only those documents.")
    version: str | None = Field(None, description="Only with document_ids: search only this version of the documents (for example '2.0').")
    effective_on: str | None = Field(None, description="Only with document_ids: search the version in force on this date (YYYY-MM-DD or YYYY-MM).")
    session_id: str | None = Field(None, description="The conversation id (8-64 letters, digits, '-' or '_'). The server keeps the conversation under this id, so a follow-up like 'Why not?' is understood even after a page refresh or a restart. Omit for a one-off question.")
    history: list[HistoryTurn] | None = Field(None, max_length=12, description="The recent turns of this conversation, oldest first. Lets a follow-up like 'tell me more' be understood and keeps the customer's language.")


class CitationOut(BaseModel):
    document: str
    version: str
    page: int
    text: str
    document_id: str | None = None
    quote: str = ""
    locator: str | None = None


class ProductOut(BaseModel):
    ids: list[str]
    names: list[str]
    specified: bool


class RouterOut(BaseModel):
    method: str
    confidence: float | None = None


class AskResponse(BaseModel):
    answer: str
    status: str = Field(description="ANSWERED | SMALLTALK | CLARIFY | NOT_STATED | SAFETY | REFUSED | OUT_OF_SCOPE | NOT_COVERED | GUARDRAIL_BLOCKED | CITATION_BLOCKED | LLM_UNAVAILABLE | FACTS_NOT_VERIFIED")
    refusal_reason: str | None = Field(None, description="Short code for why it was refused, blocked or handed over")
    citations: list[CitationOut]
    product: ProductOut
    intent: str | None
    answer_kind: str | None
    router: RouterOut | None
    facts_status: str = Field(description="UNVERIFIED_DRAFT until a second person has verified the fact table")
    notice: str
    warnings: list[dict]
    flags: list[str]
    violations: list[str]
    model: str | None
    seconds: float
    scope: str = "kfs"
    documents: list[dict] = []
    evidence: list[dict] = []
    session_id: str | None = Field(None, description="The conversation this answer belongs to (echoes the request)")
    turn: int | None = Field(None, description="The number of this question within its conversation")


def create_app(assistant: Assistant | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.error = None
        app.state.assistant = assistant
        if assistant is None:
            try:
                app.state.assistant = build_assistant()
            except Exception as e:  # noqa: BLE001  (report a clear message instead of crashing the server)
                app.state.error = f"{type(e).__name__}: {str(e)[:200]}"
        yield

    app = FastAPI(title="FAB Personal Loan KFS Assistant", version="0.1.0", lifespan=lifespan,
                  description="Answers questions about the FAB conventional Personal Loan Key Facts Statement (November 2026, Version 18). Draft: figures are unverified.")
    origins = [o.strip() for o in os.environ.get("FAB_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "Authorization"])

    @app.exception_handler(LibraryError)
    async def library_error(_, e: LibraryError):
        return JSONResponse(status_code=e.status, content=dict(detail=dict(error=e.code, message=e.message, **e.extra)))

    def library():
        a = getattr(app.state, "assistant", None)
        if a is None or a.library is None:
            raise LibraryError("library_unavailable", getattr(app.state, "error", None) or "The document library is not available yet.", 503)
        return a.library

    app.include_router(build_router(library))
    from .openai_api import build_openai_router
    app.include_router(build_openai_router(lambda: ready()))                    # OpenAI-compatible /v1 for Open WebUI (docs/openai-compatible-api.md)

    def ready() -> Assistant:
        a = getattr(app.state, "assistant", None)
        if a is None:
            raise HTTPException(503, detail=dict(error="assistant_not_ready", message=getattr(app.state, "error", None) or "The assistant is still starting."))
        return a

    @app.get("/health")
    def health() -> dict:
        a = getattr(app.state, "assistant", None)
        if a is None:
            return dict(status="down", error=getattr(app.state, "error", None) or "starting")
        return a.health()

    @app.post("/ask", response_model=AskResponse)
    def ask(req: AskRequest) -> dict:
        a = ready()
        try:
            return a.ask(req.question, req.document_ids, [t.model_dump() for t in req.history] if req.history else None,
                         version=req.version, effective_on=req.effective_on, session_id=req.session_id).to_dict()
        except ValueError as e:
            raise HTTPException(400, detail=dict(error="invalid_question", message=str(e))) from None
        except LibraryError:
            raise                                  # 404 unknown document, 409 not ready, 400 mixed scope: handled with their own codes
        except Exception:  # noqa: BLE001
            raise HTTPException(500, detail=dict(error="internal_error", message="Something went wrong while answering. The question was not answered.")) from None

    # ---- /api/* : the shapes the frontend's contract (frontend/docs/API-CONTRACT.md) expects. Same assistant, same answers; only the field names differ.
    @app.get("/api/health")
    def api_health() -> dict:
        a = getattr(app.state, "assistant", None)
        if a is None:
            return dict(status="down", llm=dict(reachable=False, detail=getattr(app.state, "error", None) or "starting"), index=dict(built=False))
        h = a.health()
        key = h["llm"]["key_configured"]
        return dict(status=h["status"], version=app.version,
                    llm=dict(reachable=key, model=h["llm"]["model"], detail="Groq (key configured; not pinged by /health)" if key else "GROQ_API_KEY is not set"),
                    index=dict(built=True, detail=f"{h['retriever']['name']}; {h['retriever']['chunks']} chunks; facts: {h['facts']['status']}"))

    @app.post("/api/chat")
    def api_chat(req: AskRequest) -> dict:
        d = ask(req)
        return dict(answer=d["answer"], supported=d["status"] in ("ANSWERED", "SMALLTALK"), answer_kind=d["answer_kind"],
                    citations=[dict(document_title=c["document"], document_version=c["version"], page=c["page"], document_id=c.get("document_id"), quote=c.get("quote") or None, locator=c.get("locator")) for c in d["citations"]],
                    session_id=d.get("session_id"), turn=d.get("turn"),
                    refusal_reason=d["refusal_reason"], latency_ms=round(d["seconds"] * 1000), status=d["status"], notice=d["notice"] or None, evidence=d.get("evidence") or [])

    # ---- conversations (session memory). A session id is a random 128-bit value; whoever holds it can read that conversation. The server is local-only (see CLAUDE.md).
    @app.post("/api/sessions")
    def new_session() -> dict:
        """Start a new conversation: returns a fresh session_id with no history."""
        sid = new_session_id()
        ready().memory.create(sid)
        return dict(session_id=sid)

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict:
        """The saved conversation (questions and answers, oldest first), so a refreshed page can show it again and carry on."""
        if not valid_session_id(session_id) or not ready().memory.exists(session_id):
            raise HTTPException(404, detail=dict(error="session_not_found", message="No saved conversation with this id."))
        return dict(session_id=session_id, messages=ready().memory.messages(session_id))

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict:
        if not valid_session_id(session_id) or not ready().memory.delete(session_id):
            raise HTTPException(404, detail=dict(error="session_not_found", message="No saved conversation with this id."))
        return dict(deleted=True)

    @app.get("/api/debug/sessions/{session_id}/trace")
    def debug_trace(session_id: str, turn: int | None = None, x_debug_token: str | None = Header(None)) -> dict:
        """The full internal record of each question (context used, follow-up decision, rewritten query, retrieved chunks, answer). For developers only:
        it is switched off unless FAB_DEBUG_TOKEN is set, and then needs the same value in the X-Debug-Token header. Ordinary answers never contain this."""
        token = os.environ.get("FAB_DEBUG_TOKEN", "")
        if not token or not x_debug_token or not hmac.compare_digest(x_debug_token.encode(), token.encode()):
            raise HTTPException(404, detail=dict(error="not_found", message="Not found."))        # same answer whether the endpoint is off or the token is wrong
        a = ready()
        if not valid_session_id(session_id) or not a.memory.exists(session_id):
            raise HTTPException(404, detail=dict(error="session_not_found", message="No saved conversation with this id."))
        t = a.memory.trace(session_id, turn)
        if t is None:
            raise HTTPException(404, detail=dict(error="turn_not_found", message="No such turn."))
        return dict(session_id=session_id, trace=t)

    return app


app = create_app()
