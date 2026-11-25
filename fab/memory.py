"""Session memory: every conversation has a session_id, and its turns are saved in SQLite so they survive a page refresh and a backend restart.

What is stored, in SEPARATE tables (so one kind of text can never be mistaken for another):
  user_questions       what the customer typed, plus what we understood about it (kind, KFS concepts, products)
  assistant_responses  what the assistant answered (display and audit only)
  evidence             the KFS chunks retrieved for that turn (the ONLY verified source text)
  request_traces       the full debug record of the turn (rewriting decision, retrieved chunks, answer); never sent to ordinary users
  sessions             one row per conversation, with the compact summary of the older turns

Rules this module enforces:
  * Sessions are isolated: every read and write is keyed by session_id; nothing is ever shared or searched across sessions.
  * An earlier assistant answer is NEVER context for understanding or answering a later question. `context()` returns the customer's own earlier questions
    (and a summary built from them) only. Evidence for an answer always comes from a fresh retrieval over the KFS.
  * The last MAX_CONTEXT_TURNS *relevant* turns are the working context. Older ones are compacted into a summary of topics (no answer text), so a
    long conversation stays small. Small talk, safety messages and refusals are stored but are not "relevant" context.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import config

MAX_CONTEXT_TURNS = 10
MAX_SUMMARY_TOPICS = 20
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
# Turns whose answer was a real answer about the KFS. Everything else (greetings, safety messages, refusals, clarifications, errors) is not topic context.
RELEVANT_STATUSES = ("ANSWERED", "NOT_STATED", "NOT_COVERED", "GUARDRAIL_BLOCKED", "CITATION_BLOCKED", "FACTS_NOT_VERIFIED", "LLM_UNAVAILABLE")

DEFAULT_DB = config.DATA_DIR / "sessions" / "sessions.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  summary_topics TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS user_questions (
  session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_no INTEGER NOT NULL,
  text TEXT NOT NULL,
  lang TEXT,
  kind TEXT NOT NULL,                 -- standalone | followup | smalltalk | clarify
  concept_ids TEXT NOT NULL DEFAULT '[]',
  products TEXT NOT NULL DEFAULT '[]',  -- the products in force for the turn (named by the customer, here or earlier in the same topic)
  status TEXT,                         -- the status of the answer (filled in when the answer is recorded)
  created_at TEXT NOT NULL,
  PRIMARY KEY (session_id, turn_no)
);
CREATE TABLE IF NOT EXISTS assistant_responses (
  session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_no INTEGER NOT NULL,
  text TEXT NOT NULL,
  status TEXT NOT NULL,
  citations TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  PRIMARY KEY (session_id, turn_no)
);
CREATE TABLE IF NOT EXISTS evidence (
  session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_no INTEGER NOT NULL,
  n INTEGER NOT NULL,                  -- the evidence number [n] the model saw
  chunk_id TEXT,
  document_id TEXT,
  page INTEGER,
  text TEXT NOT NULL,
  PRIMARY KEY (session_id, turn_no, n)
);
CREATE TABLE IF NOT EXISTS request_traces (
  session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  turn_no INTEGER NOT NULL,
  trace TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (session_id, turn_no)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_session_id() -> str:
    return uuid.uuid4().hex


def valid_session_id(session_id: str | None) -> bool:
    return bool(session_id) and bool(SESSION_ID_RE.match(session_id))


@dataclass
class TurnMeta:
    """What the resolver needs to know about one earlier customer question. Never contains an assistant answer."""
    turn_no: int
    text: str
    kind: str = "standalone"
    concept_ids: list[str] = field(default_factory=list)
    products: list[str] = field(default_factory=list)
    status: str | None = None

    def to_dict(self) -> dict:
        return dict(turn=self.turn_no, text=self.text, kind=self.kind, concepts=self.concept_ids, products=self.products, status=self.status)


@dataclass
class Context:
    session_id: str
    turns: list[TurnMeta]                                  # the last MAX_CONTEXT_TURNS relevant customer questions, oldest first
    summary_topics: list[dict] = field(default_factory=list)   # older topics, compacted: {text, concepts, products}
    total_turns: int = 0

    def summary_text(self) -> str:
        return "; ".join(t["text"] for t in self.summary_topics)


class SessionStore:
    """SQLite-backed, thread-safe. `path=":memory:"` is for tests (then nothing survives, by design)."""

    def __init__(self, path: Path | str | None = None):
        self.path = str(path) if path is not None else str(DEFAULT_DB)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)   # autocommit; explicit transactions below
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)

    # ------------------------------------------------------------------ sessions
    def create(self, session_id: str | None = None) -> str:
        sid = session_id or new_session_id()
        if not valid_session_id(sid):
            raise ValueError("session_id must be 8 to 64 letters, digits, '-' or '_'.")
        with self._lock:
            now = _now()
            self._db.execute("INSERT OR IGNORE INTO sessions (session_id, created_at, updated_at) VALUES (?,?,?)", (sid, now, now))
        return sid

    def exists(self, session_id: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)).fetchone() is not None

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,)).rowcount > 0

    # ------------------------------------------------------------------ context for the resolver
    def context(self, session_id: str) -> Context:
        """The customer's own earlier questions (last 10 relevant) + the compact summary of older ones. No assistant text, ever."""
        with self._lock:
            row = self._db.execute("SELECT summary_topics FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if row is None:
                return Context(session_id, [])
            total = self._db.execute("SELECT COUNT(*) FROM user_questions WHERE session_id = ?", (session_id,)).fetchone()[0]
            marks = ",".join("?" * len(RELEVANT_STATUSES))
            rows = self._db.execute(
                f"SELECT * FROM user_questions WHERE session_id = ? AND status IN ({marks}) ORDER BY turn_no DESC LIMIT ?",
                (session_id, *RELEVANT_STATUSES, MAX_CONTEXT_TURNS)).fetchall()
        turns = [TurnMeta(r["turn_no"], r["text"], r["kind"], json.loads(r["concept_ids"]), json.loads(r["products"]), r["status"]) for r in reversed(rows)]
        return Context(session_id, turns, json.loads(row["summary_topics"]), total)

    # ------------------------------------------------------------------ recording a turn
    def record_turn(self, session_id: str, *, question: str, lang: str | None, kind: str, concept_ids: list[str], products: list[str],
                    answer: str, status: str, citations: list[dict], evidence: list[dict], trace: dict) -> int:
        """Saves one completed turn atomically (question, answer, evidence, trace) and returns its turn number."""
        with self._lock:
            self.create(session_id)
            now = _now()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                turn = self._db.execute("SELECT COALESCE(MAX(turn_no), 0) + 1 FROM user_questions WHERE session_id = ?", (session_id,)).fetchone()[0]
                self._db.execute("INSERT INTO user_questions VALUES (?,?,?,?,?,?,?,?,?)",
                                 (session_id, turn, question, lang, kind, json.dumps(concept_ids), json.dumps(products), status, now))
                self._db.execute("INSERT INTO assistant_responses VALUES (?,?,?,?,?,?)", (session_id, turn, answer, status, json.dumps(citations, ensure_ascii=False), now))
                for i, e in enumerate(evidence, 1):
                    self._db.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?)",
                                     (session_id, turn, e.get("n", i), e.get("chunk_id"), e.get("document_id"), e.get("page"), str(e.get("text", ""))[:2000]))
                trace = dict(trace, turn=turn)
                self._db.execute("INSERT INTO request_traces VALUES (?,?,?,?)", (session_id, turn, json.dumps(trace, ensure_ascii=False), now))
                self._compact(session_id)
                self._db.execute("UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return turn

    def _compact(self, session_id: str) -> None:
        """Fold the relevant customer questions that fell out of the 10-turn window into the summary (a list of topics: their own words, concepts, products)."""
        marks = ",".join("?" * len(RELEVANT_STATUSES))
        old = self._db.execute(
            f"SELECT * FROM user_questions WHERE session_id = ? AND status IN ({marks}) AND kind != 'followup' ORDER BY turn_no DESC LIMIT -1 OFFSET ?",
            (session_id, *RELEVANT_STATUSES, MAX_CONTEXT_TURNS)).fetchall()
        # Only the standalone questions that left the window become summary topics (a follow-up has no topic of its own).
        window_start = self._db.execute(
            f"SELECT MIN(turn_no) FROM (SELECT turn_no FROM user_questions WHERE session_id = ? AND status IN ({marks}) ORDER BY turn_no DESC LIMIT ?)",
            (session_id, *RELEVANT_STATUSES, MAX_CONTEXT_TURNS)).fetchone()[0]
        topics = []
        for r in reversed(old):
            if window_start is not None and r["turn_no"] < window_start:
                topics.append(dict(text=r["text"][:200], concepts=json.loads(r["concept_ids"]), products=json.loads(r["products"])))
        self._db.execute("UPDATE sessions SET summary_topics = ? WHERE session_id = ?", (json.dumps(topics[-MAX_SUMMARY_TOPICS:], ensure_ascii=False), session_id))

    # ------------------------------------------------------------------ reading back (UI restore, debugging)
    def messages(self, session_id: str) -> list[dict]:
        """The conversation as the customer saw it (questions and answers, oldest first). For re-displaying a conversation after a refresh."""
        with self._lock:
            qs = self._db.execute("SELECT turn_no, text, created_at FROM user_questions WHERE session_id = ? ORDER BY turn_no", (session_id,)).fetchall()
            ans = {r["turn_no"]: r for r in self._db.execute("SELECT * FROM assistant_responses WHERE session_id = ?", (session_id,)).fetchall()}
        out = []
        for q in qs:
            out.append(dict(turn=q["turn_no"], role="user", text=q["text"], created_at=q["created_at"]))
            a = ans.get(q["turn_no"])
            if a:
                out.append(dict(turn=q["turn_no"], role="assistant", text=a["text"], status=a["status"], citations=json.loads(a["citations"]), created_at=a["created_at"]))
        return out

    def evidence(self, session_id: str, turn_no: int) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT n, chunk_id, document_id, page, text FROM evidence WHERE session_id = ? AND turn_no = ? ORDER BY n", (session_id, turn_no)).fetchall()
        return [dict(r) for r in rows]

    def trace(self, session_id: str, turn_no: int | None = None) -> dict | list[dict] | None:
        """One turn's debug trace (or all of them when turn_no is None). Internal: only the guarded debug endpoint returns this."""
        with self._lock:
            if turn_no is None:
                rows = self._db.execute("SELECT trace FROM request_traces WHERE session_id = ? ORDER BY turn_no", (session_id,)).fetchall()
                return [json.loads(r["trace"]) for r in rows]
            row = self._db.execute("SELECT trace FROM request_traces WHERE session_id = ? AND turn_no = ?", (session_id, turn_no)).fetchone()
        return json.loads(row["trace"]) if row else None

    def close(self) -> None:
        with self._lock:
            self._db.close()
