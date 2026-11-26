import { useEffect, useRef, useState } from "react";
import { ChatProvider, useChat, useOptionalChat } from "@/chat/ChatContext";
import { ConversationList } from "@/components/chat/ConversationList";
import { AssistantBubble, ErrorBubble, TypingIndicator, UserBubble } from "@/components/chat/Bubbles";
import { Hero } from "@/components/chat/Hero";
import { PromptCard } from "@/components/chat/PromptCard";
import { ScopePicker } from "@/components/chat/ScopePicker";
import { AssistantMessage, evidencePageMap, reasonTitle } from "@/components/chat/AssistantMessage";
import { SourcesPanel as CitationList } from "@/components/chat/SourcesPanel";

// The pieces moved to components/chat/. They are re-exported here so older imports keep working.
export { AssistantMessage, CitationList, evidencePageMap, reasonTitle };

function ChatView() {
  const { shell, messages, busy, ask, retry, histError } = useChat();
  const [input, setInput] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const empty = messages.length === 0;

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  const send = (q: string) => {
    setInput("");
    void ask(q);
  };

  const box = (
    <>
      <ScopePicker />
      <PromptCard value={input} onChange={setInput} onSubmit={() => send(input)} busy={busy} hero={empty} />
    </>
  );

  return (
    <div className="flex h-full min-h-0">
      {!shell && (
        <aside className="glass m-3 me-0 hidden w-64 shrink-0 flex-col rounded-2xl p-3 md:flex">
          <ConversationList variant="panel" showNew />
        </aside>
      )}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {histError && <p className="px-4 pt-2 text-xs text-warn" role="note">Chat history is unavailable in this browser. Chatting still works.</p>}
        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto" aria-live="polite">
          {empty ? (
            <Hero onPick={send}>{box}</Hero>
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-6">
              {messages.map((m) =>
                m.role === "user" ? (
                  <UserBubble key={m.id} text={m.text} />
                ) : m.role === "assistant" ? (
                  <AssistantBubble key={m.id}>
                    <AssistantMessage res={m.res} source={m.source} />
                  </AssistantBubble>
                ) : (
                  <ErrorBubble key={m.id} text={m.text} onRetry={() => retry(m.id)} busy={busy} />
                ),
              )}
              {busy && <TypingIndicator />}
              <div ref={endRef} />
            </div>
          )}
        </div>
        {!empty && (
          <div className="mx-auto w-full max-w-3xl px-4 pb-4">
            {box}
            <p className="mt-2 text-center text-[0.68rem] text-muted">Answers come only from the Key Facts Statement. Figures are a draft until a second person verifies them.</p>
          </div>
        )}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const inShell = useOptionalChat();
  return inShell ? <ChatView /> : <ChatProvider><ChatView /></ChatProvider>;
}
