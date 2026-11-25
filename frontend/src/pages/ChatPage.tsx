import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, BookOpen, History as HistoryIcon, MessageSquarePlus, Search, Send, ShieldAlert, Trash2 } from "lucide-react";
import { api } from "@/api";
import type { ChatResponse, DataSource } from "@/api/types";
import { Badge, Button, Card, Dialog, DialogContent, DialogDescription, DialogTitle, Input } from "@/components/ui/primitives";
import { PageHeader, SourceBadge, Spinner } from "@/components/shared";
import { FormattedAnswer } from "@/components/FormattedAnswer";
import { getHistory, type History } from "@/history";
import type { Conversation } from "@/history/store";
import { cn } from "@/lib/utils";

// Suggested questions are plain customer wording. They are NOT test questions and carry no expected answer.
const SUGGESTIONS = [
  "What is the maximum loan amount?",
  "What is the minimum salary I need?",
  "What fees do I pay if I settle early?",
  "What is the late payment fee?",
  "What is the maximum loan period?",
  "Is the interest rate guaranteed?",
];

type Msg =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; res: ChatResponse; source: DataSource }
  | { id: number; role: "error"; text: string };

// Backend refusal codes -> plain words. Unknown codes are made readable, never shown raw.
const REASONS: Record<string, string> = {
  not_stated_in_kfs: "Not stated in the Key Facts Statement",
  lost_or_stolen_card: "Card or fraud issue: contact the bank",
  loan_decision: "I can't make loan decisions",
};
// What happened, in customer words, by backend status. Used when the backend sends `status`; otherwise the code-based titles above apply.
const STATUS_TITLES: Record<string, string> = {
  CLARIFY: "Which topic do you mean?",
  NOT_STATED: "Not stated in the document",
  NOT_COVERED: "Not found in the document",
  SAFETY: "Card or fraud issue: contact the bank",
  REFUSED: "I can't help with that",
  OUT_OF_SCOPE: "Outside this document",
  GUARDRAIL_BLOCKED: "I couldn't give a checked answer",
  CITATION_BLOCKED: "I couldn't give a checked answer",
  LLM_UNAVAILABLE: "The answer service is unavailable",
  FACTS_NOT_VERIFIED: "Answers are on hold",
};
const UNAVAILABLE_HINT: Record<string, string> = {
  rate_limited: "Too many requests right now. Please wait a moment and try again.",
  timeout: "The answer service took too long. Please try again.",
  not_configured: "The answer service is not set up yet.",
  provider_error: "The answer service had a problem. Please try again in a moment.",
};
// The "nothing is shown because inventing could be wrong" note only fits when a draft was held back, not for plain "not stated" or refusals.
const SHOW_NO_FIGURES_NOTE = (status?: string) => !status || ["NOT_COVERED", "GUARDRAIL_BLOCKED", "CITATION_BLOCKED"].includes(status);

export const reasonTitle = (code?: string, status?: string) =>
  status && STATUS_TITLES[status]
    ? STATUS_TITLES[status]
    : !code ? "Not supported by the document" : REASONS[code] ?? code.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// [n] in an answer is the n-th retrieved evidence item; show customers its page instead of the number.
export const evidencePageMap = (res: ChatResponse): Record<number, number> | undefined =>
  res.evidence && res.evidence.length ? Object.fromEntries(res.evidence.map((e) => [e.n, e.page])) : undefined;

export function CitationList({ res }: { res: ChatResponse }) {
  if (res.citations.length === 0) return null;
  return (
    <ul className="mt-3 space-y-2" aria-label="Sources">
      {res.citations.map((c, i) => (
        <li key={i} className="rounded-md border border-line bg-tint/60 p-2.5 text-xs">
          <div className="flex items-start gap-2 text-heading">
            <BookOpen className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            <p className="min-w-0 leading-snug">
              <span className="font-medium">{c.document_title}</span>
              <span className="text-muted"> · {c.document_version} · </span>
              <Link to={`/document?page=${c.page}`} className="whitespace-nowrap font-medium text-accent underline underline-offset-2">
                Page {c.page}
              </Link>
            </p>
          </div>
          {c.quote && <p className="mt-1 text-muted">“{c.quote}”</p>}
        </li>
      ))}
    </ul>
  );
}

export function AssistantMessage({ res, source }: { res: ChatResponse; source: DataSource }) {
  if (!res.supported) {
    // Real backend: `answer` holds the assistant's own refusal wording and `refusal_reason` a short code.
    const known = res.refusal_reason ? REASONS[res.refusal_reason] : undefined;
    const body = res.answer?.trim() || (!known && res.refusal_reason ? res.refusal_reason : "") || "The Key Facts Statement does not contain enough information to answer this question.";
    return (
      <div className="rounded-lg border border-warn/30 bg-warn-bg p-4" data-testid="unsupported">
        <div className="flex items-center gap-2 font-medium text-warn">
          <ShieldAlert className="h-4 w-4" aria-hidden /> {reasonTitle(res.refusal_reason, res.status)}
        </div>
        <div className="mt-2 text-ink"><FormattedAnswer text={body} /></div>
        {res.status === "LLM_UNAVAILABLE" && res.refusal_reason && UNAVAILABLE_HINT[res.refusal_reason] && (
          <p className="mt-2 text-sm text-ink">{UNAVAILABLE_HINT[res.refusal_reason]}</p>
        )}
        {SHOW_NO_FIGURES_NOTE(res.status) && (
          <p className="mt-2 text-xs text-muted">No figures are shown because inventing an answer could be wrong for a bank customer.</p>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {res.mock && <Badge tone="warn">MOCK lookup</Badge>}
          {res.latency_ms !== undefined && <span className="text-xs text-muted">{(res.latency_ms / 1000).toFixed(1)} s</span>}
        </div>
      </div>
    );
  }
  return (
    <div>
      <FormattedAnswer text={res.answer} hideSource={res.citations.length > 0} evidencePages={evidencePageMap(res)} />
      <CitationList res={res} />
      {res.notice && <p className="mt-2 text-xs text-muted" data-testid="answer-notice">{res.notice}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {res.mock && (
          <Badge tone="warn" title="The AI assistant backend is not connected. This is a keyword lookup, not a generated answer.">
            MOCK lookup, not the AI assistant
          </Badge>
        )}
        <SourceBadge source={source} />
        {res.answer_kind && <Badge tone="info">{res.answer_kind.replace(/_/g, " ")}</Badge>}
        {res.latency_ms !== undefined && <span className="text-xs text-muted">{(res.latency_ms / 1000).toFixed(1)} s</span>}
      </div>
    </div>
  );
}

const when = (iso: string) => {
  const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString([], { day: "numeric", month: "short" });
};

export function HistoryPanel({
  conversations, activeId, search, onSearch, onNew, onOpen, onDelete, onClearAll, persistent,
}: {
  conversations: Conversation[]; activeId: string | null; search: string; onSearch: (s: string) => void;
  onNew: () => void; onOpen: (id: string) => void; onDelete: (c: Conversation) => void; onClearAll: () => void; persistent: boolean;
}) {
  return (
    <div className="flex h-full min-h-0 flex-col" aria-label="Chat history">
      <Button onClick={onNew} className="w-full"><MessageSquarePlus className="h-4 w-4" /> New chat</Button>
      <div className="relative mt-3">
        <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
        <label htmlFor="hsearch" className="sr-only">Search history</label>
        <Input id="hsearch" className="pl-9" placeholder="Search history…" value={search} onChange={(e) => onSearch(e.target.value)} />
      </div>
      <ul className="mt-3 min-h-0 flex-1 space-y-1 overflow-y-auto pr-0.5" data-testid="conversation-list">
        {conversations.length === 0 && <li className="px-2 py-3 text-sm text-muted">{search ? "No matching chats." : "No saved chats yet."}</li>}
        {conversations.map((c) => (
          <li key={c.id} className="group relative">
            <button
              onClick={() => onOpen(c.id)}
              aria-current={c.id === activeId}
              className={cn("w-full rounded-md px-3 py-2 pr-9 text-left cursor-pointer", c.id === activeId ? "bg-tint-2 text-heading" : "hover:bg-tint")}
            >
              <span className="block truncate text-sm font-medium">{c.title}</span>
              <span className="block text-xs text-muted">{when(c.updated_at)} · {c.message_count} messages</span>
            </button>
            <button
              onClick={() => onDelete(c)}
              aria-label={`Delete chat: ${c.title}`}
              className="absolute right-1.5 top-2 rounded p-1.5 text-muted opacity-60 hover:bg-bad-bg hover:text-bad hover:opacity-100 focus-visible:opacity-100 cursor-pointer"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </li>
        ))}
      </ul>
      {conversations.length > 0 && <Button variant="ghost" size="sm" className="mt-2 text-bad" onClick={onClearAll}>Clear all history</Button>}
      <p className="mt-2 text-xs text-muted">
        {persistent ? "Saved in a SQLite database in this browser only. Do not type real customer details." : "This browser blocked storage, so history is lost when you close the tab."}
      </p>
    </div>
  );
}

export default function ChatPage() {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  // Which conversations are waiting for an answer. Starting or opening another chat is never blocked by a slow answer.
  const [pending, setPending] = useState<string[]>([]);
  const [hist, setHist] = useState<History | null>(null);
  const [histError, setHistError] = useState(false);
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const activeRef = useRef<string | null>(null);
  activeRef.current = activeId;
  const busy = pending.includes(activeId ?? "local");     // only THIS chat is busy while its own answer is loading
  const [search, setSearch] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const [toDelete, setToDelete] = useState<Conversation | "all" | null>(null);
  const idRef = useRef(0);
  // The server keeps each conversation under a session id. A saved chat uses its own id; a chat that could not be saved locally gets a temporary one.
  const tempSession = useRef(crypto.randomUUID());
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getHistory().then(
      (h) => {
        setHist(h);
        setConvs(h.store.listConversations());
      },
      () => setHistError(true), // chat still works without history
    );
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  const refresh = (h = hist, q = search) => {
    if (h) setConvs(h.store.listConversations(q));
  };

  function openConversation(id: string) {
    if (!hist) return;
    setActiveId(id);
    setShowHistory(false);
    setMessages(
      hist.store.getMessages(id).map<Msg>((m) =>
        m.role === "user"
          ? { id: ++idRef.current, role: "user", text: m.text }
          : { id: ++idRef.current, role: "assistant", res: m.response ?? { answer: m.text, supported: true, citations: [] }, source: m.source ?? "api" },
      ),
    );
  }

  function newChat() {
    tempSession.current = crypto.randomUUID();      // a new conversation = a new session id = no memory of the old one
    setActiveId(null);
    setMessages([]);
    setShowHistory(false);
  }

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setInput("");
    // What the customer typed earlier in THIS chat (not other chats), so "kya hai ye" / "tell me more" are understood. Only their own words are sent.
    const history = messages.filter((m): m is Extract<Msg, { role: "user" }> => m.role === "user").slice(-6).map((m) => ({ role: "user" as const, text: m.text.slice(0, 600) }));
    setMessages((m) => [...m, { id: ++idRef.current, role: "user", text: q }]);
    let convId = activeId;
    try {
      if (hist) {
        if (!convId) {
          convId = hist.store.createConversation(q).id;
          setActiveId(convId);
        }
        hist.store.addMessage(convId, { role: "user", text: q });
        refresh();
      }
    } catch {
      convId = null; // saving failed: keep chatting without history
    }
    const key = convId ?? "local";
    setPending((p) => [...p, key]);
    const stillHere = () => (activeRef.current ?? "local") === key;
    try {
      const r = await api.chat(q, history, convId ?? tempSession.current);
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
      if (stillHere()) setMessages((m) => [...m, { id: ++idRef.current, role: "error", text: e instanceof Error ? e.message : "Something went wrong" }]);
    } finally {
      setPending((p) => {
        const i = p.indexOf(key);
        return i < 0 ? p : [...p.slice(0, i), ...p.slice(i + 1)];
      });
    }
  }

  function confirmDelete() {
    if (!hist || !toDelete) return;
    if (toDelete === "all") {
      hist.store.clearAll();
      setActiveId(null);
      setMessages([]);
    } else {
      hist.store.deleteConversation(toDelete.id);
      if (toDelete.id === activeId) {
        setActiveId(null);
        setMessages([]);
      }
    }
    setToDelete(null);
    refresh();
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void ask(input);
  };

  return (
    <div className="flex h-[calc(100vh-7.5rem)] min-h-[28rem] flex-col">
      <PageHeader
        title="Chat Assistant"
        subtitle="Ask about the FAB Conventional Personal Loan. Answers must come from the Key Facts Statement and show their source page."
        right={
          hist && (
            <Button variant="outline" size="sm" className="lg:hidden" onClick={() => setShowHistory((v) => !v)} aria-expanded={showHistory}>
              <HistoryIcon className="h-4 w-4" /> History
            </Button>
          )
        }
      />
      {histError && <p className="mb-2 text-xs text-warn" role="note">Chat history is unavailable in this browser. Chatting still works.</p>}
      <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[17rem_minmax(0,1fr)]">
        {hist && (
          <Card className={cn("min-h-0 p-3", showHistory ? "block" : "hidden", "lg:block")}>
            <HistoryPanel
              conversations={convs}
              activeId={activeId}
              search={search}
              onSearch={(q) => {
                setSearch(q);
                refresh(hist, q);
              }}
              onNew={newChat}
              onOpen={openConversation}
              onDelete={(c) => setToDelete(c)}
              onClearAll={() => setToDelete("all")}
              persistent={hist.persistent}
            />
          </Card>
        )}
        <Card className={cn("flex min-h-0 flex-col", showHistory && "hidden lg:flex")}>
          <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-5" aria-live="polite">
            {messages.length === 0 && (
              <div className="mx-auto max-w-xl py-6 text-center">
                <p className="font-medium text-heading">How can I help with your personal loan question?</p>
                <p className="mt-1 text-sm text-muted">This assistant cannot approve or reject a loan, and never asks for your OTP or PIN.</p>
                <div className="mt-5 flex flex-wrap justify-center gap-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      onClick={() => void ask(s)}
                      className="rounded-full border border-line bg-surface px-3.5 py-1.5 text-sm text-heading hover:bg-tint cursor-pointer"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) =>
              m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[85%] rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 text-sm text-white">{m.text}</p>
                </div>
              ) : (
                <div key={m.id} className="flex">
                  <div className="max-w-[92%] rounded-2xl rounded-bl-sm border border-line bg-surface px-4 py-3 sm:max-w-[80%]">
                    {m.role === "assistant" ? (
                      <AssistantMessage res={m.res} source={m.source} />
                    ) : (
                      <div className="flex items-start gap-2 text-sm text-bad" role="alert">
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                        <span>Sorry, something went wrong: {m.text}. Please try again.</span>
                      </div>
                    )}
                  </div>
                </div>
              ),
            )}
            {busy && (
              <div className="flex items-center gap-2 text-sm text-muted" role="status">
                <Spinner /> Looking in the Key Facts Statement…
              </div>
            )}
            <div ref={endRef} />
          </div>
          <form onSubmit={onSubmit} className="flex gap-2 border-t border-line p-3 sm:p-4">
            <label htmlFor="q" className="sr-only">Your question</label>
            <Input id="q" value={input} onChange={(e) => setInput(e.target.value)} placeholder="Type your question…" maxLength={500} autoComplete="off" disabled={busy} />
            <Button type="submit" disabled={busy || !input.trim()} aria-label="Send">
              <Send className="h-4 w-4" /> <span className="hidden sm:inline">Send</span>
            </Button>
          </form>
        </Card>
      </div>

      <Dialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        {toDelete && (
          <DialogContent>
            <DialogTitle className="pr-6 text-lg font-semibold text-bad">{toDelete === "all" ? "Delete all chat history?" : "Delete this chat?"}</DialogTitle>
            <DialogDescription className="mt-2 text-sm text-ink">
              {toDelete === "all" ? "Every saved conversation will be removed from this browser." : `"${toDelete.title}" will be removed from this browser.`} This cannot be undone.
            </DialogDescription>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="outline" onClick={() => setToDelete(null)}>Cancel</Button>
              <Button className="bg-bad hover:bg-bad/90" onClick={confirmDelete}><Trash2 className="h-4 w-4" /> Delete</Button>
            </div>
          </DialogContent>
        )}
      </Dialog>
    </div>
  );
}
