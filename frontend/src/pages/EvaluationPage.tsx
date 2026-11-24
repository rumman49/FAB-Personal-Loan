import { useMemo, useState } from "react";
import { api } from "@/api";
import type { EvalStage } from "@/api/types";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { DraftNotice, EmptyBlock, ErrorBlock, LoadingBlock, PageHeader, SourceBadge, useAsync } from "@/components/shared";
import { cn, dec, pct } from "@/lib/utils";

const METRIC_LABEL: Record<string, string> = {
  "hit@1": "Hit@1", "hit@3": "Hit@3", "hit@5": "Hit@5",
  "recall@1": "Recall@1", "recall@3": "Recall@3", "recall@5": "Recall@5",
  "ndcg@1": "nDCG@1", "ndcg@3": "nDCG@3", "ndcg@5": "nDCG@5",
  mrr: "MRR",
  "page_hit@1": "Page hit@1", "page_hit@3": "Page hit@3", "page_hit@5": "Page hit@5",
  "fact_hit@1": "Fact hit@1", "fact_hit@3": "Fact hit@3", "fact_hit@5": "Fact hit@5", "fact_recall@5": "Fact recall@5",
};
const fmt = (k: string, v: number | undefined) => (k === "mrr" ? dec(v) : pct(v));

export function StageTable({ stage }: { stage: EvalStage }) {
  const keys = useMemo(() => {
    const seen: string[] = [];
    stage.rows.forEach((r) => Object.keys(r.metrics).forEach((k) => !seen.includes(k) && seen.push(k)));
    return seen;
  }, [stage]);
  const groups = useMemo(() => {
    const m = new Map<string, typeof stage.rows>();
    stage.rows.forEach((r) => m.set(r.group ?? "", [...(m.get(r.group ?? "") ?? []), r]));
    return [...m.entries()];
  }, [stage]);

  if (stage.rows.length === 0) return <EmptyBlock title="No results" text="The backend reported no measured results for this stage." />;
  return (
    <div className="space-y-4">
      {groups.map(([group, rows]) => (
        <Card key={group} className="overflow-x-auto">
          {group && <CardHeader><CardTitle>{group}</CardTitle></CardHeader>}
          <table className="w-full min-w-[40rem] text-left text-sm">
            <thead className="border-b border-line bg-tint text-xs uppercase tracking-wide text-heading">
              <tr>
                <th scope="col" className="px-4 py-3 font-semibold">Method</th>
                {keys.map((k) => <th key={k} scope="col" className="px-3 py-3 text-right font-semibold">{METRIC_LABEL[k] ?? k}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className="border-b border-line last:border-0">
                  <th scope="row" className="px-4 py-2.5 text-left font-medium text-heading">{r.name}</th>
                  {keys.map((k) => <td key={k} className="px-3 py-2.5 text-right tabular-nums">{fmt(k, r.metrics[k])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ))}
    </div>
  );
}

export default function EvaluationPage() {
  const { data, error, loading, source, reload } = useAsync(() => api.evaluation());
  const [active, setActive] = useState<string | null>(null);
  const stage = data?.stages.find((s) => s.stage === (active ?? data.stages[0]?.stage));

  return (
    <>
      <PageHeader title="Evaluation Dashboard" subtitle="Measured retrieval benchmark results from the project. Nothing on this page is estimated or sample data." right={<SourceBadge source={source} />} />
      {error ? <ErrorBlock message={error} onRetry={reload} /> : loading || !data ? <LoadingBlock rows={5} /> : data.stages.length === 0 ? (
        <EmptyBlock title="No benchmark has been run yet" text="Results will appear here once the backend reports measured experiments." />
      ) : (
        <>
          <DraftNotice>
            <strong>Preliminary results, no winner declared.</strong> Scores are measured against AI-written, unverified relevance labels, on templated questions
            that repeat. Differences of a few points are not reliable. A final retrieval or chunking strategy has not been approved.
          </DraftNotice>
          <div className="mb-5 grid gap-3 sm:grid-cols-3">
            {data.stages.map((s) => (
              <Card key={s.stage} className="p-4">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-semibold text-heading">Stage {s.stage}</p>
                  <Badge tone="warn">Preliminary</Badge>
                </div>
                <p className="mt-1 text-xs text-muted">{s.title}</p>
                <p className="mt-2 text-xs"><span className="text-muted">Questions scored:</span> {s.questions?.toLocaleString()}</p>
                <p className="text-xs"><span className="text-muted">Labels:</span> {s.label_status}</p>
              </Card>
            ))}
          </div>

          <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Benchmark stage">
            {data.stages.map((s) => (
              <button
                key={s.stage}
                role="tab"
                aria-selected={stage?.stage === s.stage}
                onClick={() => setActive(s.stage)}
                className={cn("rounded-md border px-3.5 py-2 text-sm font-medium cursor-pointer", stage?.stage === s.stage ? "border-primary bg-primary text-white" : "border-line bg-surface hover:bg-tint")}
              >
                Stage {s.stage}: {s.title}
              </button>
            ))}
          </div>

          {stage && (
            <>
              <p className="mb-3 text-sm text-muted">{stage.status}</p>
              <StageTable stage={stage} />
              {stage.caveats.length > 0 && (
                <Card className="mt-4">
                  <CardHeader><CardTitle>Not measured, blocked or not tested</CardTitle></CardHeader>
                  <CardContent>
                    <ul className="list-disc space-y-1.5 pl-5 text-sm text-ink">{stage.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
                  </CardContent>
                </Card>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}
