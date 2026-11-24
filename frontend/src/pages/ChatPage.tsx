import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, BookOpen, Send, ShieldAlert } from "lucide-react";
import { api } from "@/api";
import type { ChatResponse, DataSource } from "@/api/types";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";
import { PageHeader, SourceBadge, Spinner } from "@/components/shared";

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

export function CitationList({ res }: { res: ChatResponse }) {
  if (res.citations.length === 0) return null;
  return (
    <ul className="mt-3 space-y-2" aria-label="Sources">
      {res.citations.map((c, i) => (
        <li key={i} className="rounded-md border border-line bg-tint/60 p-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-heading">
            <BookOpen className="h-3.5 w-3.5" aria-hidden />
            <span className="font-medium">{c.document_title}</span>
            <span>· {c.document_version}</span>
            <Link to={`/document?page=${c.page}`} className="font-medium text-accent underline underline-offset-2">
              Page {c.page}
            </Link>
          </div>
          {c.quote && <p className="mt-1 text-muted">“{c.quote}”</p>}
        </li>
      ))}
    </ul>
  );
}

export function AssistantMessage({ res, source }: { res: ChatResponse; source: DataSource }) {
  if (!res.supported) {
    return (
      <div className="rounded-lg border border-warn/30 bg-warn-bg p-4" data-testid="unsupported">
        <div className="flex items-center gap-2 font-medium text-warn">
          <ShieldAlert className="h-4 w-4" aria-hidden /> Not supported by the document
        </div>
        <p className="mt-1 text-sm text-ink">
          {res.refusal_reason ?? "The Key Facts Statement does not contain enough information to answer this question."}
        </p>
        <p className="mt-2 text-xs text-muted">No answer is shown because inventing one could be wrong for a bank customer.</p>
        {res.mock && <Badge tone="warn" className="mt-2">MOCK lookup</Badge>}
      </div>
    );
  }
  return (
    <div>
      <p className="whitespace-pre-line text-sm leading-relaxed">{res.answer}</p>
      <CitationList res={res} />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {res.mock && (
          <Badge tone="warn" title="The AI assistant backend is not connected. This is a keyword lookup, not a generated answer.">
            MOCK lookup, not the AI assistant
          </Badge>
        )}
        <SourceBadge source={source} />
        {res.answer_kind && <Badge tone="info">{res.answer_kind}</Badge>}
        {res.latency_ms !== undefined && <span className="text-xs text-muted">{(res.latency_ms / 1000).toFixed(1)} s</span>}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const idRef = useRef(0);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setInput("");
    setMessages((m) => [...m, { id: ++idRef.current, role: "user", text: q }]);
    setBusy(true);
    try {
      const r = await api.chat(q);
      setMessages((m) => [...m, { id: ++idRef.current, role: "assistant", res: r.data, source: r.source }]);
    } catch (e) {
      setMessages((m) => [...m, { id: ++idRef.current, role: "error", text: e instanceof Error ? e.message : "Something went wrong" }]);
    } finally {
      setBusy(false);
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void ask(input);
  };

  return (
    <div className="flex h-[calc(100vh-7.5rem)] min-h-[28rem] flex-col">
      <PageHeader title="Chat Assistant" subtitle="Ask about the FAB Conventional Personal Loan. Answers must come from the Key Facts Statement and show their source page." />
      <Card className="flex min-h-0 flex-1 flex-col">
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
  );
}
