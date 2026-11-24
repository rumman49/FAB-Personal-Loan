import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { AlertTriangle, DatabaseZap, Loader2, RefreshCw, Server } from "lucide-react";
import { Badge, Button, Card, Skeleton } from "@/components/ui/primitives";
import type { DataSource, Sourced } from "@/api/types";

/** Load data from the API layer with loading / error / reload handling. */
export function useAsync<T>(fn: () => Promise<Sourced<T>>) {
  const [state, setState] = useState<{ loading: boolean; error?: string; data?: T; source?: DataSource }>({ loading: true });
  const fnRef = useRef(fn);
  fnRef.current = fn; // always call the latest loader (it may depend on props such as a document id)
  const load = useCallback((silent: boolean) => {
    if (!silent) setState((s) => ({ ...s, loading: true, error: undefined }));
    fnRef.current().then(
      (r) => setState({ loading: false, data: r.data, source: r.source }),
      (e: unknown) => setState((s) => ({ ...s, loading: false, error: e instanceof Error ? e.message : "Something went wrong" })),
    );
  }, []);
  const run = useCallback(() => load(false), [load]);
  const refresh = useCallback(() => load(true), [load]); // no loading flash: for polling
  useEffect(run, [run]);
  return { ...state, reload: run, refresh };
}

export function SourceBadge({ source }: { source?: DataSource }) {
  if (!source) return null;
  return source === "api" ? (
    <Badge tone="ok" title="Data came from the FastAPI backend">
      <Server className="h-3 w-3" /> Live backend
    </Badge>
  ) : (
    <Badge tone="warn" title="Backend endpoint not available. Showing a read-only copy of real project files.">
      <DatabaseZap className="h-3 w-3" /> Snapshot (offline copy)
    </Badge>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-heading sm:text-3xl">{title}</h1>
        <div className="mt-2 h-[3px] w-10 rounded-full bg-brass" aria-hidden />
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-muted">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

export function LoadingBlock({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="space-y-3">
      <span className="sr-only">Loading</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
    </div>
  );
}

export function ErrorBlock({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Card className="border-bad/30 bg-bad-bg/40 p-5" role="alert">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" />
        <div className="flex-1">
          <p className="font-medium text-bad">Could not load this section</p>
          <p className="mt-1 text-sm text-ink">{message}</p>
          {onRetry && (
            <Button variant="outline" size="sm" className="mt-3" onClick={onRetry}>
              <RefreshCw className="h-3.5 w-3.5" /> Try again
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}

export function EmptyBlock({ title, text }: { title: string; text: string }) {
  return (
    <Card className="p-8 text-center">
      <p className="font-medium text-heading">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-muted">{text}</p>
    </Card>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={`h-4 w-4 animate-spin ${className ?? ""}`} aria-hidden />;
}

/** Draft-data warning used wherever AI-extracted, unreviewed data is shown. */
export function DraftNotice({ children }: { children: ReactNode }) {
  return (
    <div className="mb-5 flex items-start gap-3 rounded-lg border border-warn/30 bg-warn-bg px-4 py-3 text-sm text-warn" role="note">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div>{children}</div>
    </div>
  );
}
