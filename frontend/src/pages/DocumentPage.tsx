import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ExternalLink } from "lucide-react";
import { api } from "@/api";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/primitives";
import { Link } from "react-router-dom";
import { DraftNotice, EmptyBlock, ErrorBlock, LoadingBlock, PageHeader, SourceBadge, useAsync } from "@/components/shared";
import { cn, label } from "@/lib/utils";

export default function DocumentPage() {
  const [params, setParams] = useSearchParams();
  const list = useAsync(() => api.documents());
  const docs = list.data ?? [];
  const wanted = params.get("id");
  const docId = docs.find((d) => d.document_id === wanted)?.document_id ?? docs[0]?.document_id;

  // Reload detail/pages when the selected document changes.
  const info = useAsync(() => (docId ? api.documentDetail(docId) : Promise.resolve({ data: undefined as never, source: "api" as const })));
  const pages = useAsync(() => (docId ? api.documentPages(docId) : Promise.resolve({ data: [], source: "api" as const })));
  const facts = useAsync(() => api.facts());
  const [viewChoice, setView] = useState<"pdf" | "text">("pdf");
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    info.reload();
    pages.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docId]);

  const d = info.data;
  const view = d?.pdf_url ? viewChoice : "text"; // the backend serves no original PDF for uploaded documents
  const count = d?.page_count ?? 0;
  const raw = Number(params.get("page") ?? 1);
  const page = Number.isInteger(raw) && raw >= 1 && (count === 0 || raw <= count) ? raw : 1;
  const select = (id: string, n = 1) => setParams({ id, page: String(n) });
  const go = (n: number) => setParams({ id: docId ?? "", page: String(n) });

  if (list.error) return <ErrorBlock message={list.error} onRetry={list.reload} />;
  if (info.error) return <ErrorBlock message={info.error} onRetry={info.reload} />;
  if (!list.loading && docs.length === 0)
    return (
      <>
        <PageHeader title="Document Explorer" />
        <EmptyBlock title="No documents in the library" text="Upload a PDF in the Document Library first." />
      </>
    );

  const docFacts = (facts.data ?? []).filter((f) => f.document_id.toLowerCase() === (docId ?? "").toLowerCase());
  const pageFacts = docFacts.filter((f) => Number(f.page_number) === page);
  const pageData = pages.data?.find((p) => p.page === page);
  const text = pageData?.text;
  const tables = pageData?.tables ?? [];
  const hasText = (pages.data?.length ?? 0) > 0;

  return (
    <>
      <PageHeader
        title="Document Explorer"
        subtitle="A document page by page, with its original PDF, extracted text and the figures extracted from each page."
        right={<SourceBadge source={info.source} />}
      />
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <label htmlFor="docsel" className="text-sm text-muted">Document</label>
        <select
          id="docsel"
          value={docId ?? ""}
          onChange={(e) => select(e.target.value)}
          className="h-10 min-w-0 max-w-full flex-1 rounded-md border border-line bg-surface px-3 text-sm sm:max-w-md"
        >
          {docs.map((x) => <option key={x.document_id} value={x.document_id}>{x.name} ({x.version})</option>)}
        </select>
        <Button asChild variant="outline" size="sm"><Link to="/documents">Open Document Library</Link></Button>
      </div>
      {info.loading || !d ? (
        <LoadingBlock rows={3} />
      ) : (
        <>
          <Card className="mb-5">
            <CardContent className="grid gap-4 pt-5 sm:grid-cols-2 lg:grid-cols-4">
              <Meta k="Document" v={d.name} />
              <Meta k="Type" v={d.doc_type} />
              <Meta k="Version" v={d.version} />
              <Meta k="Date" v={d.date} />
              <Meta k="Pages" v={d.page_count === null ? "unknown" : String(d.page_count)} />
              <Meta k="Extraction" v={d.extraction_status} />
              <Meta k="Second-person review" v={d.review_status} />
              <Meta k="Licence" v={d.licence_status} />
              <div className="sm:col-span-2 lg:col-span-4">
                <p className="text-xs text-muted">SHA-256 of the original PDF</p>
                <p className="break-all font-mono text-xs text-heading">{d.sha256}</p>
              </div>
            </CardContent>
          </Card>

          {!d.pdf_url && (
            <p className="mb-3 text-sm text-muted" data-testid="no-pdf">The original PDF is not available from the backend for this document, so only the extracted text and tables are shown.</p>
          )}
          {(d.warnings ?? []).map((w) => <p key={w} className="mb-2 text-sm text-warn">Note: {w}</p>)}
          <div className="mb-3 flex flex-wrap items-center gap-2" role="tablist" aria-label="Pages">
            {Array.from({ length: count }, (_, i) => i + 1).map((n) => (
              <button
                key={n}
                role="tab"
                aria-selected={n === page}
                onClick={() => go(n)}
                className={cn(
                  "h-9 min-w-9 rounded-md border px-3 text-sm font-medium cursor-pointer",
                  n === page ? "border-primary bg-primary text-white" : "border-line bg-surface text-heading hover:bg-tint",
                )}
              >
                {n}
              </button>
            ))}
            {d.page_count === null && (
              <label className="flex items-center gap-2 text-sm text-muted">
                Page
                <input type="number" min={1} value={page} onChange={(e) => go(Math.max(1, Number(e.target.value) || 1))} className="h-9 w-20 rounded-md border border-line px-2 text-ink" />
                <span className="text-xs">(page count unknown)</span>
              </label>
            )}
            <div className="ml-auto flex gap-2">
              <Button size="sm" variant={view === "pdf" ? "default" : "outline"} onClick={() => setView("pdf")} disabled={!d.pdf_url} title={d.pdf_url ? undefined : "The backend does not serve the original PDF for this document yet"}>Original PDF</Button>
              <Button size="sm" variant={view === "text" ? "default" : "outline"} onClick={() => setView("text")}>Extracted text</Button>
            </div>
          </div>

          <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
            <Card className="overflow-hidden">
              {view === "pdf" && d.pdf_url ? (
                <>
                  <iframe title={`${d.name} page ${page}`} src={`${d.pdf_url}#page=${page}&view=FitH`} className="h-[70vh] w-full" />
                  <p className="border-t border-line p-2 text-right text-xs">
                    <a className="inline-flex items-center gap-1 text-accent underline" href={d.pdf_url} target="_blank" rel="noreferrer">
                      Open full PDF <ExternalLink className="h-3 w-3" />
                    </a>
                  </p>
                </>
              ) : (
                <div className="max-h-[70vh] overflow-auto p-4">
                  {pages.loading ? <LoadingBlock rows={6} /> : pages.error ? <ErrorBlock message={pages.error} onRetry={pages.reload} /> : !hasText ? (
                    <p className="text-sm text-muted" data-testid="no-text">No extracted text is available for this document ({d.extraction_status}). The original PDF can still be viewed.</p>
                  ) : (
                    <>
                      <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-ink">{text?.replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim() || "No text on this page."}</pre>
                      {tables.map((t, i) => (
                        <div key={t.table_id ?? i} className="mt-4 overflow-x-auto" data-testid="page-table">
                          <p className="mb-1 text-xs font-medium text-muted">Table {t.table_id ?? i + 1}</p>
                          <table className="w-full border-collapse text-xs">
                            <tbody>
                              {t.rows.map((row, ri) => (
                                <tr key={ri}>{row.map((c, ci) => <td key={ci} className="border border-line px-2 py-1 align-top">{String(c ?? "")}</td>)}</tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ))}
                    </>
                  )}
                </div>
              )}
            </Card>

            {docFacts.length > 0 ? <Card className="h-fit">
              <CardHeader>
                <CardTitle>Figures cited from page {page}</CardTitle>
              </CardHeader>
              <CardContent>
                <DraftNotice>Extracted by AI. Not yet checked by a second person.</DraftNotice>
                {facts.loading ? <LoadingBlock rows={3} /> : facts.error ? <ErrorBlock message={facts.error} onRetry={facts.reload} /> : pageFacts.length === 0 ? (
                  <p className="text-sm text-muted">No extracted figures reference this page.</p>
                ) : (
                  <ul className="max-h-[50vh] space-y-2 overflow-auto pr-1">
                    {pageFacts.map((f) => (
                      <li key={f.fact_id} className="rounded-md border border-line p-2.5 text-xs">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone="info">{f.product_id}</Badge>
                          <span className="font-medium text-heading">{label(f.fact_name)}</span>
                        </div>
                        <p className="mt-1 text-muted">“{f.source_text}”</p>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card> : (
              <Card className="h-fit p-5 text-sm text-muted">No extracted figures exist for this document. Extraction and review status are shown above.</Card>
            )}
          </div>
        </>
      )}
    </>
  );
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <p className="text-xs text-muted">{k}</p>
      <p className="text-sm font-medium text-heading">{v}</p>
    </div>
  );
}
