import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import { api, checkHealth } from "@/api";
import type { SettingStatus } from "@/api/types";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { ErrorBlock, LoadingBlock, PageHeader, SourceBadge, useAsync } from "@/components/shared";

const STATUS: Record<SettingStatus, { text: string; tone: "ok" | "warn" | "neutral" | "info" }> = {
  APPROVED: { text: "Configured / approved", tone: "ok" },
  CANDIDATES_ONLY: { text: "Candidates only, not approved", tone: "warn" },
  NOT_BUILT: { text: "Not built", tone: "neutral" },
  PROPOSED: { text: "Proposed", tone: "info" },
};

function Row({ k, children }: { k: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 border-b border-line py-2.5 text-sm last:border-0 sm:flex-row sm:gap-4">
      <dt className="w-40 shrink-0 text-muted">{k}</dt>
      <dd className="min-w-0 break-words text-ink">{children}</dd>
    </div>
  );
}

export default function SettingsPage() {
  const settings = useAsync(() => api.settings());
  const health = useAsync(() => checkHealth());

  const h = health.data;
  const s = settings.data;
  return (
    <>
      <PageHeader title="System Settings" subtitle="What is connected, what is configured, and what is still only proposed. This page is read-only." right={<SourceBadge source={settings.source} />} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Backend connection and health</CardTitle></CardHeader>
          <CardContent>
            {health.loading || !h ? <LoadingBlock rows={3} /> : (
              <dl>
                <Row k="Backend (FastAPI)">
                  {health.source === "api" ? <Badge tone="ok"><CheckCircle2 className="h-3 w-3" /> Connected</Badge> : <Badge tone="bad"><XCircle className="h-3 w-3" /> Not reachable</Badge>}
                </Row>
                <Row k="System health">{h.status === "ok" ? <Badge tone="ok">OK</Badge> : h.status === "degraded" ? <Badge tone="warn">Degraded</Badge> : <Badge tone="bad">Down</Badge>}</Row>
                <Row k="Answer model (Groq)">
                  {h.llm.reachable ? <Badge tone="ok">Reachable{h.llm.model ? `: ${h.llm.model}` : ""}</Badge> : <Badge tone="bad">Not reachable</Badge>}
                  {h.llm.detail && <span className="ml-2 text-muted">{h.llm.detail}</span>}
                </Row>
                <Row k="Search index">{h.index.built ? <Badge tone="ok">Built</Badge> : <Badge tone="neutral">Not built</Badge>}{h.index.detail && <span className="ml-2 text-muted">{h.index.detail}</span>}</Row>
                {h.version && <Row k="Backend version">{h.version}</Row>}
              </dl>
            )}
            {health.source === "snapshot" && <p className="mt-3 text-xs text-muted">Start the FastAPI backend on 127.0.0.1:8000 to connect. The page then uses live data.</p>}
          </CardContent>
        </Card>

        {settings.error ? <ErrorBlock message={settings.error} onRetry={settings.reload} /> : settings.loading || !s ? <Card className="p-5"><LoadingBlock rows={4} /></Card> : (
          <>
            <Card>
              <CardHeader><CardTitle>Answer model</CardTitle></CardHeader>
              <CardContent>
                <dl>
                  <Row k="Status"><Badge tone={STATUS[s.llm.status].tone}>{STATUS[s.llm.status].text}</Badge></Row>
                  <Row k="Model">{s.llm.name}</Row>
                  <Row k="Runtime">{s.llm.runtime} at <span className="font-mono text-xs">{s.llm.host}</span></Row>
                  <Row k="Note">{s.llm.note}</Row>
                </dl>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle>Embedding model</CardTitle></CardHeader>
              <CardContent>
                <dl>
                  <Row k="Status"><Badge tone={STATUS[s.embedding.status].tone}>{STATUS[s.embedding.status].text}</Badge></Row>
                  <Row k="Library">{s.embedding.library}</Row>
                  <Row k="Note">{s.embedding.note}</Row>
                </dl>
                <ul className="mt-3 space-y-2">
                  {s.embedding.candidates.map((c) => (
                    <li key={c.key} className="rounded-md border border-line p-2.5 text-xs">
                      <p className="font-medium text-heading">{c.repo} <Badge tone="warn" className="ml-1">Candidate</Badge></p>
                      <p className="mt-0.5 break-all font-mono text-muted">revision {c.revision.slice(0, 12)} · {c.size_mb} MB</p>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle>Index and pending decisions</CardTitle></CardHeader>
              <CardContent>
                <dl><Row k="Search index"><Badge tone={STATUS[s.index.status].tone}>{STATUS[s.index.status].text}</Badge> <span className="ml-1">{s.index.note}</span></Row></dl>
                <p className="mb-1.5 mt-3 text-sm font-medium text-heading">Still pending</p>
                <ul className="space-y-1.5 text-sm">
                  {s.pending.map((p) => <li key={p} className="flex items-start gap-2"><CircleDashed className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />{p}</li>)}
                </ul>
                <p className="mt-3 text-xs text-muted">Source: {s.source}</p>
              </CardContent>
            </Card>
          </>
        )}
      </div>
    </>
  );
}
