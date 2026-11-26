// SNAPSHOT / MOCK ADAPTER. Everything here reads copies of real project files (public/snapshot, made by `npm run snapshot`).
// No scores, facts or answers are invented. Chat is a keyword lookup over the draft fact table and is labelled MOCK.
import { DOC_TYPES } from "./types";
import type { Api, ChatResponse, Citation, DocumentPage, DocumentRecord, UploadMeta, EvalRow, EvalStage, Fact, HealthResponse, SettingsResponse } from "./types";

const base = `${import.meta.env.BASE_URL}snapshot/`;
const cache = new Map<string, Promise<unknown>>();

function load<T>(file: string): Promise<T> {
  if (!cache.has(file)) {
    cache.set(
      file,
      fetch(base + file).then((r) => {
        if (!r.ok) throw new Error(`Snapshot file missing: ${file}. Run "npm run snapshot".`);
        return r.json();
      }),
    );
  }
  return cache.get(file) as Promise<T>;
}

export const DOC_TITLE = "FAB Personal Loan: Key Facts Statement";

// ---------- chat lookup (pure, unit tested) ----------
const STOP = new Set("a an the of for to is are what whats how do does i my me can be in on at and or if it this that with about much many there any".split(" "));
const SYN: Record<string, string[]> = {
  fee: ["fee", "fees", "charge", "charges", "cost"],
  rate: ["rate", "rates", "interest"],
  salary: ["salary", "income"],
  period: ["period", "tenor", "tenure", "months", "duration"],
  amount: ["amount", "limit", "maximum", "max", "borrow"],
  early: ["early", "settle", "settlement", "prepay", "prepayment"],
  late: ["late", "overdue", "delay", "missed"],
};

export function tokens(text: string): string[] {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9%.\s_]/g, " ")
    .split(/\s+/)
    .filter((w) => w && !STOP.has(w));
}

function expand(words: string[]): Set<string> {
  const out = new Set(words);
  for (const group of Object.values(SYN)) if (words.some((w) => group.includes(w))) group.forEach((g) => out.add(g));
  return out;
}

export function lookupFacts(question: string, facts: Fact[], max = 3): { fact: Fact; score: number }[] {
  const q = expand(tokens(question));
  if (q.size === 0) return [];
  return facts
    .filter((f) => f.product_id !== "ILLUSTRATION")
    .map((fact) => {
      const hay = new Set(tokens(`${fact.fact_name.replace(/_/g, " ")} ${fact.source_text} ${fact.condition} ${fact.customer_segment}`));
      let score = 0;
      q.forEach((w) => hay.has(w) && score++);
      return { fact, score };
    })
    .filter((s) => s.score >= 2)
    .sort((a, b) => b.score - a.score)
    .slice(0, max);
}

export function mockChat(question: string, facts: Fact[], version: string): ChatResponse {
  const hits = lookupFacts(question, facts);
  if (hits.length === 0) {
    return {
      answer: "",
      supported: false,
      citations: [],
      refusal_reason:
        "No figure in the draft fact table matches this question closely enough. The real assistant is not connected, so nothing was generated.",
      mock: true,
    };
  }
  const lines = hits.map(({ fact }) => {
    const who = fact.product_id === "ALL" ? "All products (reading to be confirmed)" : `${fact.product_id}: ${fact.product_name}`;
    return `• ${who}: "${fact.source_text}" (page ${fact.page_number})`;
  });
  const citations: Citation[] = hits.map(({ fact }) => ({
    document_title: DOC_TITLE,
    document_version: version,
    page: Number(fact.page_number),
    quote: fact.source_text,
  }));
  return {
    answer: `Closest printed text in the KFS (keyword match on the unverified draft fact table, not an AI answer):\n${lines.join("\n")}`,
    supported: true,
    citations,
    mock: true,
  };
}

// ---------- evaluation normaliser (pure, unit tested) ----------
type Raw = Record<string, any>;
const num = (o: Raw, keys: string[]): Record<string, number> =>
  Object.fromEntries(keys.filter((k) => typeof o[k] === "number").map((k) => [k, o[k] as number]));
const strs = (...vals: unknown[]): string[] => vals.filter((v): v is string => typeof v === "string" && v.length > 0);

export function normaliseStages(a: Raw, b: Raw, c: Raw): EvalStage[] {
  const stageA: EvalStage = {
    stage: "A",
    title: "Baselines (BM25, fixed chunking)",
    status: "PRELIMINARY",
    label_status: a.label_status,
    questions: a.questions,
    rows: (a.results as Raw[]).map<EvalRow>((r) => ({ name: r.name, metrics: num(r, ["page_hit@1", "page_hit@3", "page_hit@5"]) })),
    caveats: strs(a.not_measured && `Not measured: ${a.not_measured}`),
  };
  const bKeys = ["fact_hit@1", "fact_hit@3", "fact_hit@5", "fact_recall@5"];
  const stageB: EvalStage = {
    stage: "B",
    title: "Chunking methods",
    status: "PRELIMINARY",
    label_status: b.label_status,
    questions: b.questions,
    rows: [
      ...(b.results as Raw[]).map<EvalRow>((r) => ({ name: r.name, metrics: num(r, bKeys) })),
      ...(b.floors as Raw[]).map<EvalRow>((r) => ({ group: "Reference floors", name: r.name, metrics: num(r, bKeys) })),
    ],
    caveats: strs(b.not_run && `Not run: ${b.not_run}`, b.not_measured && `Not measured: ${b.not_measured}`),
  };
  const cKeys = ["hit@1", "hit@3", "hit@5", "recall@1", "recall@3", "recall@5", "mrr", "ndcg@1", "ndcg@3", "ndcg@5"];
  const stageC: EvalStage = {
    stage: "C",
    title: "Embedding and retrieval methods",
    status: c.status,
    label_status: "UNVERIFIED draft labels",
    questions: c.scored_questions,
    rows: (c.results as Raw[]).map<EvalRow>((r) => ({ group: r.chunker, name: r.retriever, metrics: num(r, cKeys) })),
    caveats: strs(c.blocked && `Blocked: ${c.blocked}`, c.not_tested && `Not tested: ${c.not_tested}`),
  };
  return [stageC, stageB, stageA];
}


// ---------- TEMPORARY MOCK document library ----------
// Real record: the FAB KFS (from the snapshot). Uploaded files live in this browser tab only (memory + blob URLs).
// They are lost on reload. There is no extractor here, so uploads get no text, no tables and no embeddings.
export const FAB_DOC_ID = "FAB-PL-KFS-V18-2026-11";
const session: DocumentRecord[] = [];

export async function sha256Hex(buf: ArrayBuffer): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
export const isPdfBytes = (b: Uint8Array) => b.length >= 5 && String.fromCharCode(...b.slice(0, 5)) === "%PDF-";

/** Best-effort page count from the PDF text. Returns null when it cannot tell (e.g. compressed object streams). */
export function estimatePdfPages(bytes: Uint8Array): number | null {
  let text = "";
  for (let i = 0; i < bytes.length; i += 32768) text += String.fromCharCode(...bytes.subarray(i, i + 32768));
  const counts = [...text.matchAll(/\/Type\s*\/Pages?[^>]*?\/Count\s+(\d+)/g)].map((m) => Number(m[1]));
  const top = counts.length ? Math.max(...counts) : 0;
  const leaf = [...text.matchAll(/\/Type\s*\/Page(?![s\w])/g)].length;
  const n = Math.max(top, leaf);
  return n > 0 ? n : null;
}

async function listDocuments(): Promise<DocumentRecord[]> {
  const { meta, pages } = await load<{ meta: Raw; pages: DocumentPage[] }>("pages.json");
  const fab: DocumentRecord = {
    document_id: meta.document_id,
    name: DOC_TITLE,
    doc_type: "Key Facts Statement",
    version: meta.document_version,
    date: "November 2026",
    page_count: pages.length,
    sha256: meta.source_hash,
    licence_status: "PENDING (not approved)",
    extraction_status: meta.extraction_status,
    review_status: meta.review_status,
    ingestion: { state: "done" },
    pdf_url: `${base}personal-loan-en.pdf`,
    products: meta.products,
    builtin: true,
    deletable: false,
    reprocessable: false,
    warnings: ["Built-in document. Its extracted figures are an UNVERIFIED draft."],
  };
  return [fab, ...session];
}

export async function mockUpload(file: File, meta?: UploadMeta, onProgress?: (f: number) => void): Promise<DocumentRecord> {
  onProgress?.(0.05);
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  if (!isPdfBytes(bytes)) throw new Error("This file is not a valid PDF (it does not start with %PDF-).");
  onProgress?.(0.4);
  const sha256 = await sha256Hex(buf);
  const dup = (await listDocuments()).find((d) => d.sha256 === sha256);
  if (dup) throw new Error(`Duplicate: this exact file is already in the library as "${dup.name}".`);
  onProgress?.(0.7);
  const rec: DocumentRecord = {
    document_id: `MOCK-${sha256.slice(0, 12)}`,
    name: meta?.name?.trim() || file.name.replace(/\.pdf$/i, ""),
    doc_type: DOC_TYPES.find((t) => t.value === meta?.doc_type)?.label ?? "Other",
    version: meta?.version?.trim() || "Not provided",
    date: meta?.date || "Not provided",
    page_count: estimatePdfPages(bytes),
    sha256,
    licence_status: "PENDING (not approved)",
    extraction_status: "NOT EXTRACTED (mock: no backend)",
    review_status: "NOT REVIEWED",
    embedding_status: "NOT EMBEDDED (mock: no backend)",
    ingestion: { state: "done", step: "Stored in this browser tab only" },
    verification_status: "UNVERIFIED",
    deletable: true,
    reprocessable: false,
    warnings: ["Temporary mock: stored in this browser tab only. Not extracted, embedded or searchable."],
    pdf_url: URL.createObjectURL(file),
    size_bytes: file.size,
    uploaded_at: new Date().toISOString(),
  };
  session.push(rec);
  onProgress?.(1);
  return rec;
}

export const snapshotApi: Api = {
  async health(): Promise<HealthResponse> {
    return { status: "down", llm: { reachable: false, detail: "Backend not connected (snapshot mode)" }, index: { built: false } };
  },
  async deleteSession() {},
  async chat(question) {
    const [facts, pages] = await Promise.all([load<Fact[]>("facts.json"), load<{ meta: Raw }>("pages.json")]);
    return mockChat(question, facts, pages.meta.document_version);
  },
  documents: () => listDocuments(),
  async documentDetail(id) {
    const d = (await listDocuments()).find((x) => x.document_id === id);
    if (!d) throw new Error("Document not found");
    return d;
  },
  async documentPages(id) {
    if (id !== FAB_DOC_ID) return []; // the mock has no text extractor: uploaded files have no extracted pages
    return (await load<{ pages: DocumentPage[] }>("pages.json")).pages;
  },
  uploadDocument: (file, meta, onProgress) => mockUpload(file, meta, onProgress),
  async reprocessDocument() {
    throw new Error("Reprocessing needs the real backend. It is not available in mock mode.");
  },
  async deleteDocument(id) {
    if (id === FAB_DOC_ID) throw new Error("The built-in FAB KFS snapshot cannot be deleted.");
    const i = session.findIndex((d) => d.document_id === id);
    if (i < 0) throw new Error("Document not found");
    if (session[i].pdf_url) URL.revokeObjectURL(session[i].pdf_url);
    session.splice(i, 1);
  },
  facts: () => load<Fact[]>("facts.json"),
  async evaluation() {
    const [a, b, c] = await Promise.all([load<Raw>("stage_A.json"), load<Raw>("stage_B.json"), load<Raw>("stage_C.json")]);
    return { stages: normaliseStages(a, b, c) };
  },
  settings: () => load<SettingsResponse>("settings.json"),
};
