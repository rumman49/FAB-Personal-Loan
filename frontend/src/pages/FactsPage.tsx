import { useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, CircleDashed } from "lucide-react";
import { api } from "@/api";
import type { Fact } from "@/api/types";
import { Badge, Card, Dialog, DialogContent, DialogDescription, DialogTitle, Input } from "@/components/ui/primitives";
import { DraftNotice, EmptyBlock, ErrorBlock, LoadingBlock, PageHeader, SourceBadge, useAsync } from "@/components/shared";
import { isVerified, label } from "@/lib/utils";

export function VerificationBadge({ fact }: { fact: Fact }) {
  return isVerified(fact.review_status) ? (
    <Badge tone="ok"><CheckCircle2 className="h-3 w-3" /> Verified</Badge>
  ) : (
    <Badge tone="warn" title={`Extraction: ${fact.extraction_status}. Review: ${fact.review_status}`}><CircleDashed className="h-3 w-3" /> Unverified draft</Badge>
  );
}

/** Shows the value exactly as printed. Never reformats or fills in a missing number. */
export const valueOf = (f: Fact) => f.value_text || f.value_numeric || "—";

const PRODUCT_FILTERS = ["ALL_ROWS", "P1", "P2", "P3", "P4", "P5", "ALL", "ILLUSTRATION"] as const;
const FILTER_LABEL: Record<string, string> = {
  ALL_ROWS: "Everything",
  P1: "P1",
  P2: "P2",
  P3: "P3",
  P4: "P4",
  P5: "P5",
  ALL: "Applies to all (to confirm)",
  ILLUSTRATION: "Illustration only",
};

export default function FactsPage() {
  const { data, error, loading, source, reload } = useAsync(() => api.facts());
  const [q, setQ] = useState("");
  const [product, setProduct] = useState<string>("ALL_ROWS");
  const [open, setOpen] = useState<Fact | null>(null);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (data ?? []).filter(
      (f) =>
        (product === "ALL_ROWS" || f.product_id === product) &&
        (!needle || [f.fact_name, f.value_text, f.condition, f.qualifier, f.source_text, f.customer_segment].some((s) => s.toLowerCase().includes(needle))),
    );
  }, [data, q, product]);

  const verified = (data ?? []).filter((f) => isVerified(f.review_status)).length;
  const conflicts = (data ?? []).filter((f) => f.flag.includes("CONFLICT")).length;
  const productNames = useMemo(() => new Map((data ?? []).filter((f) => /^P\d$/.test(f.product_id)).map((f) => [f.product_id, f.product_name])), [data]);

  return (
    <>
      <PageHeader title="Fact Table" subtitle="Every figure extracted from the Key Facts Statement, one row per figure, with its product, condition and source page." right={<SourceBadge source={source} />} />
      {error ? <ErrorBlock message={error} onRetry={reload} /> : loading || !data ? <LoadingBlock rows={6} /> : (
        <>
          {verified === 0 && (
            <DraftNotice>
              <strong>All {data.length} rows are unverified drafts.</strong> They were extracted by AI and a second person has not checked them. Do not rely on them as final.
            </DraftNotice>
          )}
          <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
            <Badge tone="ok">{verified} verified</Badge>
            <Badge tone="warn">{data.length - verified} unverified</Badge>
            {conflicts > 0 && <Badge tone="bad"><AlertTriangle className="h-3 w-3" /> {conflicts} flagged conflicts for sponsor review</Badge>}
          </div>
          <div className="mb-4 grid gap-3 sm:grid-cols-[1fr_auto]">
            <label className="sr-only" htmlFor="fsearch">Search facts</label>
            <Input id="fsearch" placeholder="Search topic, value, condition…" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by product">
              {PRODUCT_FILTERS.map((p) => (
                <button
                  key={p}
                  aria-pressed={product === p}
                  onClick={() => setProduct(p)}
                  className={`rounded-md border px-2.5 py-1.5 text-xs font-medium cursor-pointer ${product === p ? "border-primary bg-primary text-white" : "border-line bg-surface hover:bg-tint"}`}
                >
                  {FILTER_LABEL[p]}
                </button>
              ))}
            </div>
          </div>
          {product.startsWith("P") && productNames.get(product) && <p className="mb-3 text-sm text-muted"><strong>{product}:</strong> {productNames.get(product)}</p>}

          {rows.length === 0 ? <EmptyBlock title="No matching facts" text="Try a different search or product filter." /> : (
            <Card className="overflow-x-auto">
              <table className="w-full min-w-[56rem] text-left text-sm">
                <thead className="border-b border-line bg-tint text-xs uppercase tracking-wide text-heading">
                  <tr>
                    {["Product", "Topic", "Value", "Conditions", "Page", "Status"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-semibold">{h}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((f) => (
                    <tr key={f.fact_id} className="cursor-pointer border-b border-line last:border-0 hover:bg-tint/60" onClick={() => setOpen(f)}>
                      <td className="px-4 py-3 align-top"><Badge tone={/^P\d$/.test(f.product_id) ? "info" : "neutral"}>{f.product_id}</Badge></td>
                      <td className="px-4 py-3 align-top">
                        <button className="text-left font-medium text-heading underline-offset-2 hover:underline cursor-pointer" onClick={(e) => { e.stopPropagation(); setOpen(f); }}>
                          {label(f.fact_name)}
                        </button>
                        {f.flag && <div className="mt-1"><Badge tone={f.flag.includes("CONFLICT") ? "bad" : "neutral"}>{label(f.flag.split(";")[0].toLowerCase())}</Badge></div>}
                      </td>
                      <td className="px-4 py-3 align-top font-semibold text-heading">
                        {f.operator && <span className="mr-1 text-xs font-normal text-muted">{label(f.operator)}</span>}{valueOf(f)}
                      </td>
                      <td className="max-w-xs px-4 py-3 align-top text-muted">{[f.customer_segment, f.condition, f.qualifier].filter(Boolean).join(" · ") || "—"}</td>
                      <td className="px-4 py-3 align-top">{f.page_number}</td>
                      <td className="px-4 py-3 align-top"><VerificationBadge fact={f} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
          <p className="mt-2 text-xs text-muted">Showing {rows.length} of {data.length}. Values are shown exactly as printed in the KFS.</p>
        </>
      )}

      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        {open && (
          <DialogContent>
            <DialogTitle className="pr-6 text-lg font-semibold text-heading">{label(open.fact_name)}: {valueOf(open)}</DialogTitle>
            <DialogDescription className="mt-1 text-sm text-muted">{open.fact_id} · {open.product_id}{open.product_name && ` · ${open.product_name}`}</DialogDescription>
            <div className="mt-3"><VerificationBadge fact={open} /></div>
            <dl className="mt-4 grid grid-cols-[8rem_1fr] gap-x-3 gap-y-2 text-sm">
              {([
                ["Source text", `“${open.source_text}”`],
                ["Page", `${open.page_number} (table ${open.table_id || "n/a"})`],
                ["Unit", open.unit],
                ["Operator", open.operator],
                ["Qualifier", open.qualifier],
                ["Condition", open.condition],
                ["Customer segment", open.customer_segment],
                ["Validity", open.validity_scope],
                ["Applies to", open.applies_to_products],
                ["Flag", open.flag],
                ["Document version", open.document_version],
                ["Reviewer", open.reviewer || "none yet"],
                ["Reviewer notes", open.reviewer_notes],
              ] as const).filter(([, v]) => v).map(([k, v]) => (
                <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-ink">{v}</dd></div>
              ))}
            </dl>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}
