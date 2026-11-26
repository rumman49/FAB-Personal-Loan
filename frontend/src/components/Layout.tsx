import { useCallback, useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { BarChart3, Download, Library, Menu, MessageSquare, MessageSquarePlus, PanelLeft, Settings, Table2, Trash2, X } from "lucide-react";
import { api, checkHealth, MODE } from "@/api";
import { ChatProvider, OPEN_CHAT_EVENT, useChat } from "@/chat/ChatContext";
import { ConversationList } from "@/components/chat/ConversationList";
import { FOCUS_EVENT } from "@/components/chat/PromptCard";
import { AppearanceDialog } from "@/components/AppearanceDialog";
import { Badge } from "@/components/ui/primitives";
import { useAsync } from "@/components/shared";
import { cn } from "@/lib/utils";
import type { DataSource } from "@/api/types";

// Everyday navigation: chat and the document library (the library also opens the document viewer, so there is no separate Explorer entry).
// Developer pages (fact table, evaluation, system settings) exist only when the frontend is built with VITE_DEV_PAGES=1.
export const DEV_PAGES = import.meta.env.VITE_DEV_PAGES === "1";
const GROUPS = [
  {
    title: "Workspace",
    items: [
      { to: "/", label: "Chat Assistant", icon: MessageSquare },
      { to: "/documents", label: "Document Library", icon: Library },
    ],
  },
  ...(DEV_PAGES
    ? [
        {
          title: "Developer",
          items: [
            { to: "/facts", label: "Fact Table", icon: Table2 },
            { to: "/evaluation", label: "Evaluation", icon: BarChart3 },
            { to: "/settings", label: "System Settings", icon: Settings },
          ],
        },
      ]
    : []),
];

const COLLAPSE_KEY = "fab-sidebar-collapsed-v1";
const readCollapsed = () => {
  try {
    return localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
};

export function ConnectionBadge() {
  const [src, setSrc] = useState<DataSource | "checking">("checking");
  useEffect(() => {
    checkHealth().then((r) => setSrc(r.source));
  }, []);
  if (src === "checking") return <Badge>Checking backend…</Badge>;
  return src === "api" ? <Badge tone="ok">Backend connected</Badge> : <Badge tone="warn">{MODE === "snapshot" ? "Snapshot mode" : "Backend offline: snapshot mode"}</Badge>;
}

function Brand({ collapsed }: { collapsed: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brass text-[0.7rem] font-extrabold tracking-wide text-black shadow-[0_6px_18px_-6px_var(--brass)]" aria-hidden>
        FAB
      </div>
      {!collapsed && (
        <div className="min-w-0 leading-tight">
          <p className="truncate text-sm font-bold text-white">Personal Loan</p>
          <p className="truncate text-[0.68rem] text-side-text/70">AI Assistant</p>
        </div>
      )}
    </div>
  );
}

function SidebarBody({ collapsed, onNavigate, onNewChat }: { collapsed: boolean; onNavigate: () => void; onNewChat: () => void }) {
  const docs = useAsync(() => api.documents());
  const uploaded = (docs.data ?? []).filter((d) => !d.builtin).length;
  return (
    <>
      <button
        type="button"
        onClick={onNewChat}
        title="Start a new chat (Ctrl+K)"
        className={cn("glass mb-4 flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-semibold text-white hover:brightness-125 cursor-pointer", collapsed && "justify-center px-0")}
      >
        <MessageSquarePlus className="h-4 w-4 shrink-0" aria-hidden />
        {!collapsed && (
          <>
            <span>New chat</span>
            <kbd className="ms-auto rounded border border-white/15 px-1.5 py-0.5 text-[0.62rem] font-medium text-side-text/70">Ctrl K</kbd>
          </>
        )}
      </button>

      <nav aria-label="Main" className="scroll-thin min-h-0 shrink-0 space-y-3 overflow-y-auto">
        {GROUPS.map((g) => (
          <div key={g.title}>
            {!collapsed && <p className="px-2 pb-1 text-[0.62rem] font-semibold uppercase tracking-[0.14em] text-side-text/50">{g.title}</p>}
            <div className="space-y-0.5">
              {g.items.map(({ to, label, icon: Icon }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={to === "/"}
                  onClick={onNavigate}
                  title={collapsed ? label : undefined}
                  className={({ isActive }) =>
                    cn(
                      "flex items-center gap-3 rounded-lg border px-2.5 py-2 text-[0.82rem] font-semibold",
                      collapsed && "justify-center px-0",
                      isActive ? "border-white/10 bg-side-active text-white" : "border-transparent text-side-text hover:bg-side-hover",
                    )
                  }
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden />
                  {!collapsed && <span className="truncate">{label}</span>}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      {!collapsed && (
        <div className="mt-4 flex min-h-0 flex-1 flex-col">
          <p className="px-2 pb-1 text-[0.62rem] font-semibold uppercase tracking-[0.14em] text-side-text/50">Saved conversations</p>
          <ConversationList variant="sidebar" />
        </div>
      )}
      {collapsed && <div className="flex-1" />}

      {!collapsed && (
        <Link to="/documents" onClick={onNavigate} className="glass mt-3 block rounded-xl p-3 hover:brightness-125" aria-label="Knowledge base">
          <p className="text-xs font-bold text-white">Knowledge Base</p>
          <p className="mt-0.5 text-[0.7rem] leading-snug text-side-text/70">FAB Personal Loan KFS, Version 18{uploaded > 0 ? ` + ${uploaded} uploaded document${uploaded > 1 ? "s" : ""}` : ""}</p>
          <p className="mt-1.5 text-[0.7rem] font-semibold text-accent">Open library →</p>
        </Link>
      )}
    </>
  );
}

function Shell() {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [mobileOpen, setMobileOpen] = useState(false);
  const { messages, newChat, clearCurrent, transcript } = useChat();
  const loc = useLocation();
  const nav = useNavigate();
  const onChat = loc.pathname === "/";

  const toggleCollapsed = useCallback(() => {
    setCollapsed((c) => {
      try {
        localStorage.setItem(COLLAPSE_KEY, c ? "0" : "1");
      } catch {
        /* not saved */
      }
      return !c;
    });
  }, []);

  const startNew = useCallback(() => {
    newChat();
    setMobileOpen(false);
    nav("/");
    setTimeout(() => window.dispatchEvent(new Event(FOCUS_EVENT)), 0);
  }, [newChat, nav]);

  useEffect(() => setMobileOpen(false), [loc.pathname]);
  useEffect(() => {
    const toChat = () => nav("/"); // a saved chat was opened from the sidebar while another page was showing
    window.addEventListener(OPEN_CHAT_EVENT, toChat);
    return () => window.removeEventListener(OPEN_CHAT_EVENT, toChat);
  }, [nav]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      if (e.key.toLowerCase() === "k") {
        e.preventDefault();
        startNew();
      } else if (e.key === "[") {
        e.preventDefault();
        toggleCollapsed();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [startNew, toggleCollapsed]);

  const exportChat = () => {
    if (typeof URL.createObjectURL !== "function") return;
    const url = URL.createObjectURL(new Blob([transcript()], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `fab-assistant-chat-${new Date().toISOString().slice(0, 10)}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const sidebar = (c: boolean, close?: () => void) => (
    <div className="flex h-full min-h-0 flex-col p-3.5">
      <div className="mb-4 flex items-center justify-between gap-2">
        <Brand collapsed={c} />
        {close ? (
          <button type="button" onClick={close} aria-label="Close menu" className="rounded-lg p-1.5 text-side-text hover:bg-side-hover cursor-pointer"><X className="h-4 w-4" /></button>
        ) : (
          !c && (
            <button type="button" onClick={toggleCollapsed} aria-label="Collapse sidebar" title="Collapse sidebar (Ctrl+[)" className="rounded-lg p-1.5 text-side-text/70 hover:bg-side-hover hover:text-white cursor-pointer">
              <PanelLeft className="h-4 w-4" />
            </button>
          )
        )}
      </div>
      {c && !close && (
        <button type="button" onClick={toggleCollapsed} aria-label="Expand sidebar" title="Expand sidebar (Ctrl+[)" className="mb-3 flex justify-center rounded-lg p-1.5 text-side-text/70 hover:bg-side-hover hover:text-white cursor-pointer">
          <PanelLeft className="h-4 w-4 rotate-180" />
        </button>
      )}
      <SidebarBody collapsed={c} onNavigate={() => setMobileOpen(false)} onNewChat={startNew} />
    </div>
  );

  return (
    <div className="flex h-dvh overflow-hidden bg-canvas">
      <aside className={cn("hidden shrink-0 border-e border-white/5 bg-side shadow-[4px_0_24px_-6px_rgb(0_0_0/50%)] transition-[width] duration-300 lg:block", collapsed ? "w-[4.5rem]" : "w-72")} aria-label="Sidebar">
        {sidebar(collapsed)}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
          <div className="absolute inset-y-0 start-0 w-[18rem] max-w-[85vw] border-e border-white/5 bg-side">{sidebar(false, () => setMobileOpen(false))}</div>
        </div>
      )}

      <main className="bg-workspace flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-white/5 px-3 sm:px-5">
          <div className="flex min-w-0 items-center gap-2">
            <button type="button" className="rounded-lg p-2 text-heading hover:bg-tint lg:hidden cursor-pointer" aria-label="Open menu" onClick={() => setMobileOpen(true)}>
              <Menu className="h-5 w-5" />
            </button>
            <Link to="/document" className="glass hidden min-w-0 items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-semibold text-heading sm:flex" title="Open the Key Facts Statement">
              <span className="h-2 w-2 shrink-0 rounded-full bg-accent shadow-[0_0_10px_var(--glow)]" aria-hidden />
              <span className="truncate">FAB Personal Loan KFS · Version 18</span>
            </Link>
          </div>
          <div className="flex items-center gap-1.5 sm:gap-2">
            <span className="hidden md:block"><ConnectionBadge /></span>
            {DEV_PAGES && <Link to="/settings" className="glass hidden items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-muted hover:text-heading sm:flex" title="System status and settings"><Settings className="h-3.5 w-3.5" /> Status</Link>}
            {onChat && (
              <>
                <button type="button" onClick={exportChat} disabled={messages.length === 0} className="glass hidden items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-muted hover:text-heading disabled:opacity-40 sm:flex cursor-pointer" title="Download this conversation as a text file"><Download className="h-3.5 w-3.5" /> Export</button>
                <button type="button" onClick={clearCurrent} disabled={messages.length === 0} className="glass hidden items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-muted hover:text-bad disabled:opacity-40 sm:flex cursor-pointer" title="Delete this conversation"><Trash2 className="h-3.5 w-3.5" /> Clear</button>
              </>
            )}
            <AppearanceDialog />
          </div>
        </header>
        <div className={cn("min-h-0 flex-1", onChat ? "" : "scroll-thin overflow-y-auto")}>
          {onChat ? <Outlet /> : <div className="mx-auto w-full max-w-6xl px-4 py-6 lg:px-8 lg:py-8"><Outlet /></div>}
        </div>
      </main>
    </div>
  );
}

export function Layout() {
  return (
    <ChatProvider shell>
      <Shell />
    </ChatProvider>
  );
}
