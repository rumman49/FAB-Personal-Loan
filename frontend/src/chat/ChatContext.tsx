import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Trash2 } from "lucide-react";
import { api } from "@/api";
import type { ChatResponse, DataSource } from "@/api/types";
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/primitives";
import { getHistory, type History } from "@/history";
import type { Conversation } from "@/history/store";

export type Msg =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; res: ChatResponse; source: DataSource }
  | { id: number; role: "error"; text: string; question: string };

export interface ChatCtx {
  /** true when the app shell (sidebar) shows the conversation list; false when the chat page is used on its own. */
  shell: boolean;
  hist: History | null;
  histError: boolean;
  convs: Conversation[];
  activeId: string | null;
  search: string;
  setSearch: (q: string) => void;
  messages: Msg[];
  /** only the open chat counts: another chat waiting for its answer never blocks this one */
  busy: boolean;
  ask: (question: string) => Promise<void>;
  retry: (id: number) => void;
  newChat: () => void;
  openConversation: (id: string) => void;
  requestDelete: (c: Conversation | "all") => void;
  clearCurrent: () => void;
  transcript: () => string;
  /** the id sent to the backend with every question of the open chat */
  sessionId: string;
  /** [] = the built-in Key Facts Statement; otherwise the uploaded document ids that questions are answered from */
  scopeIds: string[];
  setScopeIds: (ids: string[]) => void;
}

const Ctx = createContext<ChatCtx | null>(null);

export function useChat(): ChatCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useChat must be used inside ChatProvider");
  return c;
}
export const useOptionalChat = () => useContext(Ctx);

/** Fired when a saved chat is opened, so the app can switch to the chat page if another page is showing. */
export const OPEN_CHAT_EVENT = "fab-open-chat";
const ACTIVE_KEY = "fab-active-chat-v1";
const readActive = () => {
  try {
    return localStorage.getItem(ACTIVE_KEY);
  } catch {
    return null;
  }
};
const writeActive = (id: string | null) => {
  try {
    if (id) localStorage.setItem(ACTIVE_KEY, id);
    else localStorage.removeItem(ACTIVE_KEY);
  } catch {
    /* not saved: a refresh then starts on an empty chat */
  }
};

const stripSource = (s: string) => s.replace(/\n?Source:.*$/im, "").trim();

export function ChatProvider({ children, shell = false }: { children: ReactNode; shell?: boolean }) {
  const [messages, setMessages] = useState<Msg[]>([]);
  // Which conversations are waiting for an answer. Starting or opening another chat is never blocked by a slow answer.
  const [pending, setPending] = useState<string[]>([]);
  const [hist, setHist] = useState<History | null>(null);
  const [histError, setHistError] = useState(false);
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const activeRef = useRef<string | null>(null);
  activeRef.current = activeId;
  const [search, setSearchState] = useState("");
  const [toDelete, setToDelete] = useState<Conversation | "all" | null>(null);
  const idRef = useRef(0);
  const [restored, setRestored] = useState(false);
  const [scopeIds, setScopeIds] = useState<string[]>([]);
  const toMsgs = (rows: ReturnType<History["store"]["getMessages"]>): Msg[] =>
    rows.map<Msg>((m) =>
      m.role === "user"
        ? { id: ++idRef.current, role: "user", text: m.text }
        : { id: ++idRef.current, role: "assistant", res: m.response ?? { answer: m.text, supported: true, citations: [] }, source: m.source ?? "api" },
    );
  // A saved chat uses its own id as the session id; a chat that could not be saved locally gets a temporary one.
  const [tempSession, setTempSession] = useState(() => crypto.randomUUID());
  const busy = pending.includes(activeId ?? "local");
  const messagesRef = useRef<Msg[]>([]);
  messagesRef.current = messages;

  useEffect(() => {
    getHistory().then(
      (h) => {
        setHist(h);
        setConvs(h.store.listConversations());
        // After a browser refresh, reopen the chat that was open (its messages are in the saved history and its memory is on the server).
        const last = readActive();
        if (last && h.store.listConversations().some((c) => c.id === last)) {
          setActiveId(last);
          setMessages(toMsgs(h.store.getMessages(last)));
        }
        setRestored(true);
      },
      () => {
        setHistError(true); // chat still works without saved history
        setRestored(true);
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (restored) writeActive(activeId); // not before the restore above has read the old value
  }, [activeId, restored]);

  const refresh = useCallback(
    (h: History | null = hist, q: string = search) => {
      if (h) setConvs(h.store.listConversations(q));
    },
    [hist, search],
  );

  const setSearch = (q: string) => {
    setSearchState(q);
    refresh(hist, q);
  };

  const newChat = useCallback(() => {
    setTempSession(crypto.randomUUID()); // a new conversation = a new session id = no memory of the old one
    setActiveId(null);
    setMessages([]);
  }, []);

  const openConversation = useCallback(
    (id: string) => {
      if (!hist) return;
      setActiveId(id);
      setMessages(toMsgs(hist.store.getMessages(id)));
      window.dispatchEvent(new Event(OPEN_CHAT_EVENT));
    },
    [hist],
  );

  const run = useCallback(
    async (question: string, isRetry: boolean) => {
      const q = question.trim();
      if (!q) return;
      const before = messagesRef.current;
      // What the customer typed earlier in THIS chat (not other chats), so "kya hai ye" / "tell me more" are understood. Only their own words are sent.
      const users = before.filter((m): m is Extract<Msg, { role: "user" }> => m.role === "user");
      const history = (isRetry ? users.slice(0, -1) : users).slice(-6).map((m) => ({ role: "user" as const, text: m.text.slice(0, 600) }));
      if (!isRetry) setMessages((m) => [...m, { id: ++idRef.current, role: "user", text: q }]);
      let convId = activeRef.current;
      try {
        if (hist) {
          if (!convId) {
            convId = hist.store.createConversation(q).id;
            setActiveId(convId);
          }
          if (!isRetry) hist.store.addMessage(convId, { role: "user", text: q });
          refresh();
        }
      } catch {
        convId = null; // saving failed: keep chatting without saved history
      }
      const key = convId ?? "local";
      setPending((p) => [...p, key]);
      const stillHere = () => (activeRef.current ?? "local") === key;
      try {
        const r = await api.chat(q, history, convId ?? tempSession, scopeIds);
        if (stillHere()) setMessages((m) => [...m, { id: ++idRef.current, role: "assistant", res: r.data, source: r.source }]);
        if (hist && convId) {
          try {
            hist.store.addMessage(convId, { role: "assistant", text: r.data.answer, response: r.data, source: r.source });
            refresh();
          } catch {
            /* ignore */
          }
        }
      } catch (e) {
        if (stillHere()) setMessages((m) => [...m, { id: ++idRef.current, role: "error", text: e instanceof Error ? e.message : "Something went wrong", question: q }]);
      } finally {
        setPending((p) => {
          const i = p.indexOf(key);
          return i < 0 ? p : [...p.slice(0, i), ...p.slice(i + 1)];
        });
      }
    },
    [hist, refresh, tempSession, scopeIds],
  );

  const ask = useCallback(async (question: string) => (busy ? undefined : run(question, false)), [busy, run]);

  const retry = useCallback(
    (id: number) => {
      if (busy) return;
      const m = messagesRef.current.find((x) => x.id === id);
      if (!m || m.role !== "error") return;
      setMessages((all) => all.filter((x) => x.id !== id)); // the failed attempt is replaced by the new one; the question is not shown twice
      void run(m.question, true);
    },
    [busy, run],
  );

  const requestDelete = (c: Conversation | "all") => setToDelete(c);

  const clearCurrent = () => {
    const open = convs.find((c) => c.id === activeId);
    if (open) setToDelete(open);
    else setMessages([]);
  };

  function confirmDelete() {
    if (!toDelete) return;
    if (toDelete === "all") {
      const ids = convs.map((c) => c.id);
      hist?.store.clearAll();
      setActiveId(null);
      setMessages([]);
      ids.forEach((id) => void api.deleteSession(id).catch(() => undefined));
    } else {
      hist?.store.deleteConversation(toDelete.id);
      void api.deleteSession(toDelete.id).catch(() => undefined);     // the server forgets it too (best effort)
      if (toDelete.id === activeId) {
        setActiveId(null);
        setMessages([]);
      }
    }
    setToDelete(null);
    refresh();
  }

  const transcript = () =>
    [
      `FAB Personal Loan Assistant: conversation export`,
      `Exported ${new Date().toLocaleString()}`,
      "",
      ...messagesRef.current.flatMap((m) =>
        m.role === "user" ? [`You: ${m.text}`, ""] : m.role === "assistant" ? [`Assistant: ${stripSource(m.res.answer) || "(no answer)"}`, ...(m.res.citations.length ? [`Sources: ${m.res.citations.map((c) => `${c.document_title}, ${c.document_version}, ${c.locator || `page ${c.page}`}`).join("; ")}`] : []), ""] : [],
      ),
    ].join("\n");

  const value = useMemo<ChatCtx>(
    () => ({ shell, hist, histError, convs, activeId, search, setSearch, messages, busy, ask, retry, newChat, openConversation, requestDelete, clearCurrent, transcript, sessionId: activeId ?? tempSession, scopeIds, setScopeIds }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [shell, hist, histError, convs, activeId, search, messages, busy, ask, retry, newChat, openConversation, tempSession, scopeIds],
  );

  return (
    <Ctx.Provider value={value}>
      {children}
      <Dialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        {toDelete && (
          <DialogContent>
            <DialogTitle className="pr-6 text-lg font-semibold text-bad">{toDelete === "all" ? "Delete all chat history?" : "Delete this chat?"}</DialogTitle>
            <DialogDescription className="mt-2 text-sm text-ink">
              {toDelete === "all" ? "Every saved conversation will be removed from this browser and forgotten by the server." : `"${toDelete.title}" will be removed from this browser and forgotten by the server.`} This cannot be undone.
            </DialogDescription>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="outline" onClick={() => setToDelete(null)}>Cancel</Button>
              <Button className="bg-bad hover:bg-bad/90" onClick={confirmDelete}><Trash2 className="h-4 w-4" /> Delete</Button>
            </div>
          </DialogContent>
        )}
      </Dialog>
    </Ctx.Provider>
  );
}
