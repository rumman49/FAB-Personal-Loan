// Chat history in SQLite (sql.js = SQLite compiled to WebAssembly, running in the browser).
// This class only knows SQL. Where the database file is saved is decided by the `persist` callback (see index.ts).
import type { Database } from "sql.js";
import type { ChatResponse, DataSource } from "@/api/types";

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface StoredMessage {
  id: number;
  conversation_id: string;
  role: "user" | "assistant";
  text: string;
  /** Full assistant reply (citations, refusal reason...) so it re-renders exactly as it first did. */
  response?: ChatResponse;
  source?: DataSource;
  created_at: string;
}

export const SCHEMA = `
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user','assistant')),
  text TEXT NOT NULL,
  payload TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations(updated_at DESC);
`;

export const titleFrom = (q: string) => {
  const t = q.replace(/\s+/g, " ").trim();
  return t.length > 60 ? `${t.slice(0, 57)}…` : t || "New chat";
};

export class HistoryStore {
  constructor(
    private db: Database,
    private persist: (bytes: Uint8Array) => void = () => {},
  ) {
    this.db.run(SCHEMA);
  }

  private rows<T>(sql: string, params: (string | number)[] = []): T[] {
    const stmt = this.db.prepare(sql, params);
    const out: T[] = [];
    while (stmt.step()) out.push(stmt.getAsObject() as T);
    stmt.free();
    return out;
  }

  private save() {
    this.persist(this.db.export());
  }

  /** Newest first. Optional text search across titles and messages. */
  listConversations(search = ""): Conversation[] {
    const base = `SELECT c.id, c.title, c.created_at, c.updated_at,
        (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
      FROM conversations c`;
    const q = search.trim();
    if (!q) return this.rows<Conversation>(`${base} ORDER BY c.updated_at DESC, c.rowid DESC`);
    const like = `%${q.replace(/[\\%_]/g, (m) => `\\${m}`)}%`;
    return this.rows<Conversation>(
      `${base} WHERE c.title LIKE ? ESCAPE '\\'
         OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.text LIKE ? ESCAPE '\\')
       ORDER BY c.updated_at DESC, c.rowid DESC`,
      [like, like],
    );
  }

  createConversation(title: string, now = new Date().toISOString()): Conversation {
    const id = crypto.randomUUID();
    this.db.run("INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?,?,?,?)", [id, titleFrom(title), now, now]);
    this.save();
    return { id, title: titleFrom(title), created_at: now, updated_at: now, message_count: 0 };
  }

  getMessages(conversationId: string): StoredMessage[] {
    return this.rows<{ id: number; conversation_id: string; role: "user" | "assistant"; text: string; payload: string | null; created_at: string }>(
      "SELECT id, conversation_id, role, text, payload, created_at FROM messages WHERE conversation_id = ? ORDER BY id",
      [conversationId],
    ).map(({ payload, ...m }) => {
      let parsed: { response?: ChatResponse; source?: DataSource } = {};
      try {
        parsed = payload ? JSON.parse(payload) : {};
      } catch {
        /* damaged payload: still show the plain text */
      }
      return { ...m, response: parsed.response, source: parsed.source };
    });
  }

  addMessage(conversationId: string, m: { role: "user" | "assistant"; text: string; response?: ChatResponse; source?: DataSource }, now = new Date().toISOString()): void {
    this.db.run("INSERT INTO messages (conversation_id, role, text, payload, created_at) VALUES (?,?,?,?,?)", [
      conversationId,
      m.role,
      m.text,
      m.response ? JSON.stringify({ response: m.response, source: m.source }) : null,
      now,
    ]);
    this.db.run("UPDATE conversations SET updated_at = ? WHERE id = ?", [now, conversationId]);
    this.save();
  }

  renameConversation(id: string, title: string): void {
    this.db.run("UPDATE conversations SET title = ? WHERE id = ?", [titleFrom(title), id]);
    this.save();
  }

  deleteConversation(id: string): void {
    this.db.run("DELETE FROM conversations WHERE id = ?", [id]); // messages go too (ON DELETE CASCADE)
    this.save();
  }

  clearAll(): void {
    this.db.run("DELETE FROM conversations");
    this.save();
  }
}
