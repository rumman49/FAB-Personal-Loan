import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, FileUp, Info, RefreshCw, Search, Trash2, UploadCloud } from "lucide-react";
import { api } from "@/api";
import { DOC_TYPES, type DocumentRecord, type IngestionState } from "@/api/types";
import { Badge, Button, Card, Dialog, DialogContent, DialogDescription, DialogTitle, Input } from "@/components/ui/primitives";
import { EmptyBlock, ErrorBlock, LoadingBlock, PageHeader, SourceBadge, Spinner, useAsync } from "@/components/shared";
import { cn, statusTone } from "@/lib/utils";

const ACTIVE: IngestionState[] = ["queued", "processing"];

export function StatusChip({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{status}</Badge>;
}

export function IngestionChip({ doc }: { doc: DocumentRecord }) {
  const { state, progress, step, error } = doc.ingestion;
  if (state === "failed")
    return (
      <div className="max-w-[14rem]">
        <Badge tone="bad"><AlertTriangle className="h-3 w-3" /> Failed</Badge>
        {error && <p className="mt-1 text-xs text-bad" role="alert">{error}</p>}
      </div>
    );
  if (ACTIVE.includes(state))
    return (
      <div className="w-36" role="status">
        <Badge tone="info"><Spinner className="h-3 w-3" /> {state === "queued" ? "Queued" : "Processing"}</Badge>
        {progress !== undefined && (
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-tint-2" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)} aria-label="Ingestion progress">
            <div className="h-full bg-accent" style={{ width: `${Math.round(progress * 100)}%` }} />
          </div>
        )}
        {step && <p className="mt-1 text-xs text-muted">{step}</p>}
      </div>
    );
  return <Badge tone="neutral" title="Ingestion finished. This does not mean the document is reviewed or approved.">Ingested</Badge>;
}

const pagesOf = (d: DocumentRecord) => (d.page_count === null ? "unknown" : String(d.page_count));
const explorerLink = (d: DocumentRecord) => `/document?id=${encodeURIComponent(d.document_id)}`;

// ---------------- Upload dialog ----------------
interface Item {
  key: number;
  file: File;
  state: "waiting" | "uploading" | "done" | "error";
  progress: number;
  error?: string;
}

export function validateFile(f: File): string | undefined {
  if (!/\.pdf$/i.test(f.name) && f.type !== "application/pdf") return "Only PDF files can be uploaded.";
  if (f.size === 0) return "This file is empty.";
  return undefined;
}

function UploadDialog({ open, onOpenChange, onUploaded }: { open: boolean; onOpenChange: (o: boolean) => void; onUploaded: () => void }) {
  const [items, setItems] = useState<Item[]>([]);
  const [drag, setDrag] = useState(false);
  const [version, setVersion] = useState("");
  const [date, setDate] = useState("");
  const [docType, setDocType] = useState("other");
  const [dispName, setDispName] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const keyRef = useRef(0);

  useEffect(() => {
    if (!open) {
      setItems([]);
      setVersion("");
      setDate("");
      setDocType("other");
      setDispName("");
    }
  }, [open]);

  const add = (files: FileList | File[]) =>
    setItems((cur) => [
      ...cur,
      ...[...files].map<Item>((file) => {
        const error = validateFile(file);
        return { key: ++keyRef.current, file, state: error ? "error" : "waiting", progress: 0, error };
      }),
    ]);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrag(false);
    if (e.dataTransfer.files.length) add(e.dataTransfer.files);
  };

  const patch = (key: number, p: Partial<Item>) => setItems((cur) => cur.map((i) => (i.key === key ? { ...i, ...p } : i)));

  async function start() {
    setBusy(true);
    for (const it of items.filter((i) => i.state === "waiting")) {
      patch(it.key, { state: "uploading", progress: 0 });
      try {
        await api.uploadDocument(
          it.file,
          { version: version.trim() || undefined, date: date || undefined, doc_type: docType, name: items.length === 1 ? dispName.trim() || undefined : undefined },
          (f) => patch(it.key, { progress: f }),
        );
        patch(it.key, { state: "done", progress: 1 });
      } catch (e) {
        patch(it.key, { state: "error", error: e instanceof Error ? e.message : "Upload failed" });
      }
    }
    setBusy(false);
    onUploaded();
  }

  const waiting = items.filter((i) => i.state === "waiting").length;
  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent>
        <DialogTitle className="pr-6 text-lg font-semibold text-heading">Upload documents</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted">
          PDF files only. Uploaded documents are never treated as verified or approved. Exact duplicates are rejected.
        </DialogDescription>

        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={onDrop}
          className={cn("mt-4 flex flex-col items-center gap-2 rounded-xl border-2 border-dashed p-6 text-center", drag ? "border-accent bg-tint" : "border-line")}
          data-testid="dropzone"
        >
          <UploadCloud className="h-8 w-8 text-accent" aria-hidden />
          <p className="text-sm text-ink">Drag and drop PDF files here, or</p>
          <Button variant="outline" size="sm" onClick={() => inputRef.current?.click()} disabled={busy}>Choose files</Button>
          <input ref={inputRef} type="file" accept="application/pdf,.pdf" multiple hidden aria-label="Choose PDF files" data-testid="file-input" onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = ""; }} />
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="dtype" className="mb-1 block text-xs text-muted">Document type</label>
            <select id="dtype" value={docType} onChange={(e) => setDocType(e.target.value)} disabled={busy} className="h-10 w-full rounded-md border border-line bg-surface px-3 text-sm">
              {DOC_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="dname" className="mb-1 block text-xs text-muted">Display name (optional, single file)</label>
            <Input id="dname" value={dispName} onChange={(e) => setDispName(e.target.value)} placeholder="Defaults to the file name" disabled={busy || items.length > 1} maxLength={200} />
          </div>
          <div>
            <label htmlFor="ver" className="mb-1 block text-xs text-muted">Version label (optional)</label>
            <Input id="ver" value={version} onChange={(e) => setVersion(e.target.value)} placeholder="e.g. Version 3" disabled={busy} />
          </div>
          <div>
            <label htmlFor="dt" className="mb-1 block text-xs text-muted">Document date (optional)</label>
            <Input id="dt" type="date" value={date} onChange={(e) => setDate(e.target.value)} disabled={busy} />
          </div>
        </div>
        <p className="mt-1 text-xs text-muted">Left empty, version and date are shown as "Not provided". Nothing is guessed. Maximum file size is set by the backend.</p>

        {items.length > 0 && (
          <ul className="mt-4 space-y-2" aria-label="Files to upload">
            {items.map((it) => (
              <li key={it.key} className="rounded-md border border-line p-2.5 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate font-medium text-heading">{it.file.name}</span>
                  <span className="shrink-0 text-xs text-muted">
                    {it.state === "waiting" && "Ready"}
                    {it.state === "uploading" && `Uploading ${Math.round(it.progress * 100)}%`}
                    {it.state === "done" && <Badge tone="ok">Uploaded</Badge>}
                    {it.state === "error" && <Badge tone="bad">Failed</Badge>}
                  </span>
                </div>
                {it.state === "uploading" && (
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-tint-2" role="progressbar" aria-valuenow={Math.round(it.progress * 100)} aria-valuemin={0} aria-valuemax={100} aria-label={`Upload progress for ${it.file.name}`}>
                    <div className="h-full bg-accent" style={{ width: `${it.progress * 100}%` }} />
                  </div>
                )}
                {it.error && <p className="mt-1 text-xs text-bad" role="alert">{it.error}</p>}
              </li>
            ))}
          </ul>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>Close</Button>
          <Button onClick={() => void start()} disabled={busy || waiting === 0}>
            {busy ? <Spinner /> : <FileUp className="h-4 w-4" />} Upload {waiting > 0 ? `(${waiting})` : ""}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- Delete dialog ----------------
function DeleteDialog({ doc, onClose, onDeleted }: { doc: DocumentRecord | null; onClose: () => void; onDeleted: () => void }) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  useEffect(() => {
    setTyped("");
    setError(undefined);
  }, [doc]);

  async function confirm() {
    if (!doc) return;
    setBusy(true);
    setError(undefined);
    try {
      await api.deleteDocument(doc.document_id);
      onDeleted();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Delete failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && !busy && onClose()}>
      {doc && (
        <DialogContent>
          <DialogTitle className="pr-6 text-lg font-semibold text-bad">Delete this document?</DialogTitle>
          <DialogDescription className="mt-2 text-sm text-ink">
            You are about to delete <strong>{doc.name}</strong> ({doc.version}). This removes it from the library and may remove its extracted text and embeddings.
            It cannot be undone from here.
          </DialogDescription>
          <label htmlFor="del" className="mt-4 block text-sm text-muted">Type the document name to confirm</label>
          <Input id="del" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={doc.name} autoComplete="off" disabled={busy} />
          {doc.deletable === false && <p className="mt-2 text-sm text-warn">This document cannot be deleted right now (it is built in, or still being processed).</p>}
          {error && <p className="mt-2 text-sm text-bad" role="alert">{error}</p>}
          <div className="mt-5 flex justify-end gap-2">
            <Button variant="outline" onClick={onClose} disabled={busy}>Cancel</Button>
            <Button className="bg-bad hover:bg-bad/90" onClick={() => void confirm()} disabled={busy || typed.trim() !== doc.name || doc.deletable === false}>
              {busy ? <Spinner /> : <Trash2 className="h-4 w-4" />} Delete document
            </Button>
          </div>
        </DialogContent>
      )}
    </Dialog>
  );
}

// ---------------- Details dialog ----------------
function DetailsDialog({ doc, onClose, onChanged, onDelete }: { doc: DocumentRecord | null; onClose: () => void; onChanged: () => void; onDelete: (d: DocumentRecord) => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string }>();
  useEffect(() => setMsg(undefined), [doc]);

  async function reprocess() {
    if (!doc) return;
    setBusy(true);
    setMsg(undefined);
    try {
      await api.reprocessDocument(doc.document_id);
      setMsg({ ok: true, text: "Reprocessing started. Watch the status in the library." });
      onChanged();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Could not reprocess" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      {doc && (
        <DialogContent>
          <DialogTitle className="pr-6 text-lg font-semibold text-heading">{doc.name}</DialogTitle>
          <DialogDescription className="mt-1 break-all font-mono text-xs text-muted">{doc.document_id}</DialogDescription>
          <dl className="mt-4 grid grid-cols-[9rem_1fr] gap-x-3 gap-y-2 text-sm">
            {([
              ["Type", doc.doc_type],
              ["Version", doc.version],
              ["Date", doc.date],
              ["Pages", pagesOf(doc)],
              ["Size", doc.size_bytes ? `${(doc.size_bytes / 1024).toFixed(0)} KB` : ""],
              ["Uploaded", doc.uploaded_at ? new Date(doc.uploaded_at).toLocaleString() : ""],
              ["Extraction", doc.extraction_status],
              ["Embeddings", doc.embedding_status ?? ""],
              ["Licence", doc.licence_status],
              ["Review", doc.review_status],
              ["Verification", doc.verification_status ?? ""],
              ["Searchable", doc.searchable === undefined ? "" : doc.searchable ? "Yes" : "No"],
              ["SHA-256", doc.sha256],
            ] as const).filter(([, v]) => v).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-muted">{k}</dt>
                <dd className={cn("text-ink", k === "SHA-256" && "break-all font-mono text-xs")}>{v}</dd>
              </div>
            ))}
          </dl>
          {doc.ingestion.error && <p className="mt-3 text-sm text-bad" role="alert">Ingestion error: {doc.ingestion.error}</p>}
          {doc.stale && <p className="mt-3 text-sm text-warn">The extraction or embedding configuration changed since this document was processed. Reprocess it to bring it up to date.</p>}
          {(doc.warnings ?? []).map((w) => <p key={w} className="mt-2 text-sm text-warn">Note: {w}</p>)}
          {msg && <p className={cn("mt-3 text-sm", msg.ok ? "text-ok" : "text-bad")} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button variant="outline" onClick={() => void reprocess()} disabled={busy || doc.reprocessable === false} title={doc.reprocessable === false ? "Not available for this document" : undefined}>{busy ? <Spinner /> : <RefreshCw className="h-4 w-4" />} Reprocess</Button>
            <Button asChild variant="outline"><Link to={explorerLink(doc)}>Open in Explorer</Link></Button>
            <Button variant="outline" className="text-bad" onClick={() => onDelete(doc)} disabled={doc.deletable === false} title={doc.deletable === false ? "Built-in or still processing" : undefined}><Trash2 className="h-4 w-4" /> Delete</Button>
          </div>
        </DialogContent>
      )}
    </Dialog>
  );
}

// ---------------- Page ----------------
export default function LibraryPage() {
  const { data, error, loading, source, reload, refresh } = useAsync(() => api.documents());
  const [q, setQ] = useState("");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [details, setDetails] = useState<DocumentRecord | null>(null);
  const [toDelete, setToDelete] = useState<DocumentRecord | null>(null);

  // Poll while any document is still being ingested.
  const active = (data ?? []).some((d) => ACTIVE.includes(d.ingestion.state));
  useEffect(() => {
    if (!active) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [active, refresh]);

  const rows = useMemo(() => {
    const n = q.trim().toLowerCase();
    return (data ?? []).filter((d) => !n || [d.name, d.version, d.doc_type, d.document_id, d.sha256, d.date].some((s) => s.toLowerCase().includes(n)));
  }, [data, q]);

  return (
    <>
      <PageHeader
        title="Document Library"
        subtitle="All documents known to the assistant. Uploaded documents start as unreviewed and unapproved."
        right={
          <div className="flex items-center gap-2">
            <SourceBadge source={source} />
            <Button onClick={() => setUploadOpen(true)}><UploadCloud className="h-4 w-4" /> Upload Document</Button>
          </div>
        }
      />

      {source === "snapshot" && (
        <div className="mb-5 flex items-start gap-3 rounded-lg border border-warn/30 bg-warn-bg px-4 py-3 text-sm text-warn" role="note" data-testid="mock-banner">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          <div>
            <strong>Temporary mock mode.</strong> The backend has no document endpoints yet. The FAB KFS below is real project data. Files you upload are kept
            only in this browser tab, are lost on reload, and are not extracted, embedded or searchable.
          </div>
        </div>
      )}

      {error ? <ErrorBlock message={error} onRetry={reload} /> : loading || !data ? <LoadingBlock rows={4} /> : (
        <>
          <div className="relative mb-4">
            <Search className="pointer-events-none absolute left-3 top-3 h-4 w-4 text-muted" aria-hidden />
            <label htmlFor="dsearch" className="sr-only">Search documents</label>
            <Input id="dsearch" className="pl-9" placeholder="Search by name, version, type, date or hash…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>

          {data.length === 0 ? (
            <EmptyBlock title="No documents yet" text="Upload a PDF to start building the library." />
          ) : rows.length === 0 ? (
            <EmptyBlock title="No matching documents" text="Try a different search." />
          ) : (
            <Card className="overflow-x-auto">
              <table className="w-full min-w-[60rem] text-left text-sm">
                <thead className="border-b border-line bg-tint text-xs uppercase tracking-wide text-heading">
                  <tr>
                    {["Document", "Version", "Date", "Pages", "Extraction", "Licence", "Review", "Ingestion", ""].map((h, i) => (
                      <th key={i} scope="col" className="px-4 py-3 font-semibold">{h || <span className="sr-only">Actions</span>}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.document_id} className="border-b border-line last:border-0 hover:bg-tint/60">
                      <td className="px-4 py-3 align-top">
                        <button className="text-left font-medium text-heading underline-offset-2 hover:underline cursor-pointer" onClick={() => setDetails(d)}>{d.name}</button>
                        <p className="text-xs text-muted">{d.doc_type}</p>
                        {d.stale && <Badge tone="warn" className="mt-1" title="The extraction or embedding configuration changed since this document was processed."><RefreshCw className="h-3 w-3" /> Out of date: reprocess</Badge>}
                      </td>
                      <td className="px-4 py-3 align-top">{d.version}</td>
                      <td className="px-4 py-3 align-top whitespace-nowrap">{d.date}</td>
                      <td className="px-4 py-3 align-top">{pagesOf(d)}</td>
                      <td className="px-4 py-3 align-top"><StatusChip status={d.extraction_status} /></td>
                      <td className="px-4 py-3 align-top"><StatusChip status={d.licence_status} /></td>
                      <td className="px-4 py-3 align-top"><StatusChip status={d.review_status} /></td>
                      <td className="px-4 py-3 align-top"><IngestionChip doc={d} /></td>
                      <td className="px-4 py-3 align-top">
                        <div className="flex justify-end gap-1">
                          <Button asChild size="sm" variant="outline"><Link to={explorerLink(d)}>Open</Link></Button>
                          <Button size="sm" variant="ghost" aria-label={`Delete ${d.name}`} onClick={() => setToDelete(d)}><Trash2 className="h-4 w-4 text-bad" /></Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
          <p className="mt-2 text-xs text-muted">Showing {rows.length} of {data.length}.</p>
        </>
      )}

      <UploadDialog open={uploadOpen} onOpenChange={setUploadOpen} onUploaded={reload} />
      <DetailsDialog doc={details} onClose={() => setDetails(null)} onChanged={refresh} onDelete={(d) => { setDetails(null); setToDelete(d); }} />
      <DeleteDialog doc={toDelete} onClose={() => setToDelete(null)} onDeleted={reload} />
    </>
  );
}
