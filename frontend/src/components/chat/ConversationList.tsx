import { MessageSquarePlus, Search, Trash2 } from "lucide-react";
import { Button, Input } from "@/components/ui/primitives";
import { useChat } from "@/chat/ChatContext";
import { cn } from "@/lib/utils";
import { textDir } from "@/lib/lang";

const when = (iso: string) => {
  const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleDateString([], { day: "numeric", month: "short" });
};

/**
 * Saved conversations (kept in a SQLite database in this browser; the server keeps its own memory under the same session id).
 * `variant="sidebar"` is the dark list inside the app sidebar; `"panel"` is the stand-alone version used when the chat page is shown without the sidebar.
 */
export function ConversationList({ variant = "sidebar", showNew = false }: { variant?: "sidebar" | "panel"; showNew?: boolean }) {
  const { convs, activeId, search, setSearch, newChat, openConversation, requestDelete, hist } = useChat();
  const side = variant === "sidebar";
  return (
    <div className="flex min-h-0 flex-1 flex-col" aria-label="Chat history">
      {showNew && <Button onClick={newChat} className="w-full"><MessageSquarePlus className="h-4 w-4" /> New chat</Button>}
      <div className={cn("relative", showNew && "mt-3")}>
        <Search className="pointer-events-none absolute start-3 top-2.5 h-3.5 w-3.5 text-muted" aria-hidden />
        <label htmlFor={`hsearch-${variant}`} className="sr-only">Search history</label>
        <Input id={`hsearch-${variant}`} className={cn("h-9 ps-9 text-xs", side && "border-white/10 bg-white/5 text-side-text placeholder:text-side-text/50")} placeholder="Search history…" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      <ul className="scroll-thin mt-2 min-h-0 flex-1 space-y-0.5 overflow-y-auto pe-0.5" data-testid="conversation-list">
        {convs.length === 0 && <li className={cn("px-2 py-3 text-xs", side ? "text-side-text/60" : "text-muted")}>{search ? "No matching chats." : "No saved chats yet."}</li>}
        {convs.map((c) => {
          const on = c.id === activeId;
          return (
            <li key={c.id} className="group relative">
              <button
                onClick={() => openConversation(c.id)}
                aria-current={on}
                dir={textDir(c.title)}
                className={cn(
                  "w-full rounded-lg border px-3 py-2 pe-9 text-start cursor-pointer",
                  side ? (on ? "border-white/10 bg-side-active text-white" : "border-transparent text-side-text hover:bg-side-hover") : on ? "border-line bg-tint-2 text-heading" : "border-transparent hover:bg-tint",
                )}
              >
                <span className="block truncate text-[0.82rem] font-medium">{c.title}</span>
                <span className={cn("block text-[0.68rem]", side ? "text-side-text/60" : "text-muted")}>{when(c.updated_at)} · {c.message_count} {c.message_count === 1 ? "message" : "messages"}</span>
              </button>
              <button
                onClick={() => requestDelete(c)}
                aria-label={`Delete chat: ${c.title}`}
                className="absolute end-1.5 top-2 rounded p-1.5 text-muted opacity-0 hover:bg-bad-bg hover:text-bad focus-visible:opacity-100 group-hover:opacity-80 cursor-pointer"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </li>
          );
        })}
      </ul>
      {convs.length > 0 && (
        <Button variant="ghost" size="sm" className="mt-1 justify-start text-bad hover:bg-bad-bg" onClick={() => requestDelete("all")}>Clear all history</Button>
      )}
      <p className={cn("mt-1.5 text-[0.68rem] leading-snug", side ? "text-side-text/55" : "text-muted")}>
        {hist?.persistent !== false ? "Saved in a SQLite database in this browser only. Do not type real customer details." : "This browser blocked storage, so history is lost when you close the tab."}
      </p>
    </div>
  );
}
