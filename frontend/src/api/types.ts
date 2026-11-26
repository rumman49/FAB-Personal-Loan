// API types. PROPOSED contract: see docs/API-CONTRACT.md. The backend is the source of truth.

export type DataSource = "api" | "snapshot";
export interface Sourced<T> {
  data: T;
  source: DataSource;
}

export interface HealthResponse {
  status: "ok" | "degraded" | "down";
  llm: { reachable: boolean; model?: string; detail?: string };
  index: { built: boolean; detail?: string };
  version?: string;
}

export interface Citation {
  document_title: string;
  document_version: string;
  page: number;
  quote?: string;
  /** Readable place for formats without pages, e.g. "Sheet Fees, table row 2"; absent for plain PDF pages. */
  locator?: string | null;
  document_id?: string | null;
}

export type AnswerKind = "POLICY" | "PROCESS" | "PRODUCT_TERMS" | "ILLUSTRATE" | "HANDOFF";

/** One earlier message of the same chat. Only the customer's own messages are sent. */
export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface ChatResponse {
  answer: string;
  /** The conversation this answer belongs to (echoes the request). */
  session_id?: string | null;
  /** false = the document does not support an answer. */
  supported: boolean;
  answer_kind?: AnswerKind;
  citations: Citation[];
  refusal_reason?: string;
  /** Backend outcome: ANSWERED, NOT_STATED, NOT_COVERED, SAFETY, REFUSED, OUT_OF_SCOPE, GUARDRAIL_BLOCKED, CITATION_BLOCKED, LLM_UNAVAILABLE, FACTS_NOT_VERIFIED. */
  status?: string;
  /** Which retrieved evidence item [n] in the answer text is, and on which page of its document. */
  evidence?: { n: number; page: number; document_id?: string | null; locator?: string | null; version?: string | null; ocr?: boolean }[];
  /** Shown under an answer, for example that the figures are an unverified draft. */
  notice?: string | null;
  latency_ms?: number;
  /** Set by the mock adapter so the UI can label it. */
  mock?: boolean;
}

export type IngestionState = "queued" | "processing" | "done" | "failed";
export interface Ingestion {
  state: IngestionState;
  /** 0..1 when known */
  progress?: number;
  step?: string;
  /** Plain-words error messages from the backend (failed extraction or embedding). */
  errors?: string[];
  error?: string;
}

export const DOC_TYPES = [
  { value: "key_facts_statement", label: "Key Facts Statement" },
  { value: "policy", label: "Policy" },
  { value: "terms_and_conditions", label: "Terms and conditions" },
  { value: "product_guide", label: "Product guide" },
  { value: "regulation", label: "Regulation" },
  { value: "report", label: "Report" },
  { value: "other", label: "Other" },
] as const;

/** One entry in the document registry (view model; http.ts maps the backend record into this). */
export interface DocumentRecord {
  document_id: string;
  name: string;
  file_name?: string;
  doc_type: string;
  version: string;
  date: string;
  page_count: number | null;
  sha256: string;
  licence_status: string;
  extraction_status: string;
  review_status: string;
  /** Separate from review: whether the extracted content was independently verified. */
  verification_status?: string;
  embedding_status?: string;
  ingestion: Ingestion;
  /** null = the backend does not expose the original PDF, so it cannot be shown. */
  pdf_url: string | null;
  size_bytes?: number;
  uploaded_at?: string | null;
  builtin?: boolean;
  /** Embedding/extraction configuration changed since this document was processed: reprocess it. */
  stale?: boolean;
  searchable?: boolean;
  deletable?: boolean;
  reprocessable?: boolean;
  warnings?: string[];
  products?: { product_id: string; name: string }[];
}

export interface UploadMeta {
  version?: string;
  date?: string;
  doc_type?: string;
  name?: string;
}

export interface PageTable {
  table_id?: string;
  rows: string[][];
}

export interface DocumentPage {
  page: number;
  text: string;
  tables?: PageTable[];
}

export interface Fact {
  fact_id: string;
  document_id: string;
  product_id: string; // P1..P5, ALL or ILLUSTRATION
  product_name: string;
  fact_name: string;
  value_numeric: string;
  value_text: string;
  unit: string;
  operator: string;
  qualifier: string;
  condition: string;
  customer_segment: string;
  validity_scope: string;
  applies_to_products: string;
  page_number: string;
  table_id: string;
  source_text: string;
  document_version: string;
  flag: string;
  extraction_status: string;
  review_status: string; // only "VERIFIED" counts as verified
  reviewer: string;
  reviewer_notes: string;
}

export interface EvalRow {
  group?: string;
  name: string;
  metrics: Record<string, number>;
}
export interface EvalStage {
  stage: string;
  title: string;
  status: string;
  label_status: string;
  questions: number;
  rows: EvalRow[];
  caveats: string[];
}
export interface EvaluationResults {
  stages: EvalStage[];
}

export type SettingStatus = "APPROVED" | "CANDIDATES_ONLY" | "NOT_BUILT" | "PROPOSED";
export interface SettingsResponse {
  source: string;
  llm: { name: string; runtime: string; host: string; status: SettingStatus; note: string };
  embedding: {
    status: SettingStatus;
    library: string;
    note: string;
    candidates: { key: string; repo: string; revision: string; size_mb: number }[];
  };
  index: { status: SettingStatus; note: string };
  pending: string[];
}

/** Everything a section needs from the backend. Implemented by http.ts and snapshot.ts. */
export interface Api {
  health(): Promise<HealthResponse>;
  /** `history` = what the customer typed earlier in THIS chat (oldest first). It lets a follow-up such as "iske bare mai btao" be understood. */
  /** `sessionId` = the conversation id. The backend keeps the conversation under it (saved on the server), so follow-ups survive a refresh and a restart. */
  chat(question: string, history?: ChatTurn[], sessionId?: string, documentIds?: string[]): Promise<ChatResponse>;
  /** Forget a conversation on the server (its saved memory). Best effort: a missing session is not an error. */
  deleteSession(sessionId: string): Promise<void>;
  documents(): Promise<DocumentRecord[]>;
  documentDetail(id: string): Promise<DocumentRecord>;
  documentPages(id: string): Promise<DocumentPage[]>;
  uploadDocument(file: File, meta?: UploadMeta, onProgress?: (fraction: number) => void): Promise<DocumentRecord>;
  reprocessDocument(id: string): Promise<DocumentRecord>;
  deleteDocument(id: string): Promise<void>;
  facts(): Promise<Fact[]>;
  evaluation(): Promise<EvaluationResults>;
  settings(): Promise<SettingsResponse>;
}
