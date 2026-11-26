// Real backend adapter. Contract source of truth: fab/api.py and fab/api_documents.py (read-only for the frontend).
// This file is the ONLY place that knows the backend's field names; pages use the view models in types.ts.
import { DOC_TYPES, type Api, type DocumentPage, type DocumentRecord, type Ingestion, type UploadMeta } from "./types";

export class ApiError extends Error {
  status: number;
  /** Machine code from {detail:{error}}. Absent for a plain "route not found" 404. */
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** FastAPI errors are either {detail: "text"} or this project's {detail: {error, message}}. */
export function parseErrorBody(status: number, body: unknown, fallback: string): ApiError {
  const d = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof d === "string") return new ApiError(status, d);
  if (d && typeof d === "object") {
    const { error, message } = d as { error?: string; message?: string };
    return new ApiError(status, message || fallback, error);
  }
  return new ApiError(status, fallback);
}

async function request<T>(path: string, init?: RequestInit, timeoutMs = 130_000): Promise<T> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const res = await fetch(path, { ...init, signal: ctl.signal, headers: { "Content-Type": "application/json", ...init?.headers } });
    if (!res.ok) {
      let body: unknown;
      try {
        body = await res.json();
      } catch {
        /* not JSON */
      }
      throw parseErrorBody(res.status, body, res.statusText || `HTTP ${res.status}`);
    }
    // Vite dev servers answer unknown paths with index.html (200). Treat that as "no such endpoint".
    if (!(res.headers.get("content-type") ?? "").includes("json")) throw new ApiError(404, "Endpoint not available");
    return (await res.json()) as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (e instanceof DOMException && e.name === "AbortError") throw new ApiError(408, "The request timed out");
    throw new ApiError(0, "Cannot reach the backend");
  } finally {
    clearTimeout(timer);
  }
}

// ---------------------------------------------------------------- document mapping
type Raw = Record<string, any>;
const docTypeLabel = (v: string) => DOC_TYPES.find((t) => t.value === v)?.label ?? v;

/** Backend processing fields -> one simple ingestion state for the UI. Pure and unit tested. */
export function ingestionOf(r: Raw): Ingestion {
  const ext = String(r.extraction_status ?? "");
  const emb = String(r.embedding_status ?? "");
  const prog = (r.progress ?? {}) as { stage?: string; done?: number; total?: number };
  const frac = prog.total ? Math.min(1, (prog.done ?? 0) / prog.total) : 0;
  const errors = ((r.errors ?? []) as unknown[]).map((e) => (typeof e === "string" ? e : String((e as Raw)?.message ?? ""))).filter(Boolean);

  if (ext === "FAILED" || emb === "FAILED") return { state: "failed", errors, error: errors.join(" ") || "Processing failed." };
  if (ext === "QUEUED") return { state: "queued", progress: 0, step: "Waiting to start" };
  const processing = ext === "PROCESSING" || emb === "PROCESSING" || (emb === "PENDING" && !r.builtin);
  if (processing) {
    const stage = prog.stage ?? "";
    const overall = stage === "extracting" ? frac * 0.5 : stage === "embedding" ? 0.5 + frac * 0.5 : undefined;
    const step =
      stage === "extracting"
        ? `Extracting text and tables (page ${prog.done ?? 0} of ${prog.total ?? "?"})`
        : stage === "embedding"
          ? `Creating embeddings (${prog.done ?? 0} of ${prog.total ?? "?"})`
          : "Processing";
    return { state: "processing", progress: overall, step };
  }
  return { state: "done" };
}

export function fromBackendRecord(r: Raw): DocumentRecord {
  const version = String(r.version ?? "");
  return {
    document_id: r.document_id,
    name: r.display_name || r.name || r.document_id,
    file_name: r.name,
    doc_type: docTypeLabel(String(r.doc_type ?? "other")),
    version: !version || version === "unspecified" ? "Not provided" : version,
    date: r.date ? String(r.date) : "Not provided",
    page_count: typeof r.page_count === "number" ? r.page_count : null,
    sha256: r.sha256,
    licence_status: r.licence_status,
    extraction_status: r.extraction_status,
    embedding_status: r.embedding_status,
    review_status: r.review_status,
    verification_status: r.verification_status,
    ingestion: ingestionOf(r),
    // The backend has no endpoint that serves original PDFs. The built-in KFS has a hash-verified copy in public/snapshot.
    pdf_url: r.builtin ? `${import.meta.env.BASE_URL}snapshot/personal-loan-en.pdf` : null,
    size_bytes: r.size_bytes,
    uploaded_at: r.uploaded_at,
    builtin: !!r.builtin,
    stale: !!r.stale,
    searchable: !!r.searchable,
    deletable: r.deletable !== false,
    reprocessable: r.reprocessable !== false,
    warnings: Array.isArray(r.warnings) ? r.warnings : [],
  };
}

const enc = encodeURIComponent;

/** multipart upload with progress. XMLHttpRequest is used because fetch cannot report upload progress. */
function upload(file: File, meta: UploadMeta | undefined, onProgress?: (f: number) => void): Promise<DocumentRecord> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file);
    if (meta?.doc_type) form.append("doc_type", meta.doc_type);
    if (meta?.version) form.append("version", meta.version);
    if (meta?.date) form.append("date", meta.date);
    if (meta?.name) form.append("name", meta.name);
    xhr.open("POST", "/api/documents/upload");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onerror = () => reject(new ApiError(0, "Cannot reach the backend"));
    xhr.ontimeout = () => reject(new ApiError(408, "The upload timed out"));
    xhr.onload = () => {
      let body: unknown;
      if ((xhr.getResponseHeader("content-type") ?? "").includes("json")) {
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          /* ignore */
        }
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        return body ? resolve(fromBackendRecord(body as Raw)) : reject(new ApiError(404, "Endpoint not available"));
      }
      reject(parseErrorBody(xhr.status, body, `HTTP ${xhr.status}`));
    };
    xhr.send(form);
  });
}

/** Real backend. */
export const httpApi: Api = {
  health: () => request("/api/health", undefined, 3000),
  chat: (question, history, sessionId, documentIds) =>
    request("/api/chat", {
      method: "POST",
      body: JSON.stringify({ question, ...(history && history.length ? { history } : {}), ...(sessionId ? { session_id: sessionId } : {}), ...(documentIds && documentIds.length ? { document_ids: documentIds } : {}) }),
    }),
  async deleteSession(sessionId) {
    try {
      await request(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }, 10_000);
    } catch (e) {
      if (!(e instanceof ApiError) || ![0, 404, 405, 502, 503, 504].includes(e.status)) throw e;     // nothing saved there, or no such service: fine
    }
  },
  async documents() {
    const body = await request<{ documents: Raw[] }>("/api/documents");
    if (!Array.isArray(body?.documents)) throw new ApiError(404, "Unexpected /api/documents reply");
    return body.documents.map(fromBackendRecord);
  },
  async documentDetail(id) {
    return fromBackendRecord(await request<Raw>(`/api/documents/${enc(id)}`));
  },
  async documentPages(id) {
    const body = await request<{ pages: Raw[] }>(`/api/documents/${enc(id)}/pages`);
    return (body.pages ?? []).map<DocumentPage>((p) => ({
      page: p.page,
      text: p.text ?? "",
      // Only tables that are rows of cells are drawn. The built-in KFS tables use a different, product-column layout and are skipped.
      tables: Array.isArray(p.tables)
        ? p.tables.filter((t: Raw) => Array.isArray(t?.rows) && t.rows.every(Array.isArray)).map((t: Raw) => ({ table_id: t.table_id, rows: t.rows }))
        : [],
    }));
  },
  uploadDocument: (file, meta, onProgress) => upload(file, meta, onProgress),
  async reprocessDocument(id) {
    return fromBackendRecord(await request<Raw>(`/api/documents/${enc(id)}/reprocess`, { method: "POST" }));
  },
  // Safe delete: the backend requires the document id repeated as ?confirm=.
  async deleteDocument(id) {
    await request(`/api/documents/${enc(id)}?confirm=${enc(id)}`, { method: "DELETE" }, 30_000);
  },
  facts: () => request("/api/facts"),
  evaluation: () => request("/api/evaluation"),
  settings: () => request("/api/settings"),
};
