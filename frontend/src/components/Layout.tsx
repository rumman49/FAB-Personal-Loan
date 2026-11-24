import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { BarChart3, FileText, Library, Menu, MessageSquare, Settings, Table2, X } from "lucide-react";
import { checkHealth, MODE } from "@/api";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/primitives";
import { AppearanceDialog } from "@/components/AppearanceDialog";
import type { DataSource } from "@/api/types";

const NAV = [
  { to: "/", label: "Chat Assistant", icon: MessageSquare },
  { to: "/documents", label: "Document Library", icon: Library },
  { to: "/document", label: "Document Explorer", icon: FileText },
  { to: "/facts", label: "Fact Table", icon: Table2 },
  { to: "/evaluation", label: "Evaluation", icon: BarChart3 },
  { to: "/settings", label: "System Settings", icon: Settings },
];

export function ConnectionBadge() {
  const [src, setSrc] = useState<DataSource | "checking">("checking");
  useEffect(() => {
    checkHealth().then((r) => setSrc(r.source));
  }, []);
  if (src === "checking") return <Badge>Checking backend…</Badge>;
  return src === "api" ? <Badge tone="ok">Backend connected</Badge> : <Badge tone="warn">{MODE === "snapshot" ? "Snapshot mode" : "Backend offline: snapshot mode"}</Badge>;
}

export function Layout() {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);

  const nav = (
    <nav aria-label="Main" className="flex flex-col gap-1 p-3">
      <p className="px-3 pb-1 pt-2 text-[0.65rem] font-semibold uppercase tracking-[0.14em] text-side-text/60">Workspace</p>
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === "/"}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-md border-l-[3px] border-transparent px-3 py-2.5 text-sm font-medium text-side-text hover:bg-side-hover",
              isActive && "border-brass bg-side-active text-white",
            )
          }
        >
          <Icon className="h-4 w-4" aria-hidden /> {label}
        </NavLink>
      ))}
    </nav>
  );

  const brand = (
    <div className="flex items-center gap-3 px-5 py-5">
      <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brass text-sm font-bold text-side" aria-hidden>
        FAB
      </div>
      <div className="leading-tight">
        <p className="text-sm font-semibold text-white">Personal Loan</p>
        <p className="text-xs text-side-text">AI Assistant</p>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-full">
      <aside className="hidden w-64 shrink-0 flex-col bg-side lg:flex">
        {brand}
        {nav}
        <p className="mt-auto p-5 text-xs text-side-text/70">Single-document assistant. Not a lending decision system.</p>
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-64 bg-side">{brand}{nav}</div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line bg-surface/95 px-4 backdrop-blur lg:px-8">
          <button
            className="rounded-md p-2 text-heading hover:bg-tint lg:hidden cursor-pointer"
            aria-label={open ? "Close menu" : "Open menu"}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <p className="hidden text-sm text-muted lg:block">First Abu Dhabi Bank · Conventional Personal Loan KFS · Version 18</p>
          <div className="flex items-center gap-2">
            <ConnectionBadge />
            <AppearanceDialog />
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 lg:px-8 lg:py-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
