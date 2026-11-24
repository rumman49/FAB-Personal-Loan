import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/api";
import { fromBackendRecord, ingestionOf, parseErrorBody } from "@/api/http";

// Shape copied from a real GET /api/documents reply of the running backend (fab/api_documents.py).
const BUILTIN = {
  document_id: "fab-pl-kfs-v18-2026-11", name: "personal-loan-en.pdf", display_name: "FAB Personal Loan: Key Facts Statement (conventional)",
  doc_type: "key_facts_statement", family: "fab-personal-loan-kfs", version: "November 2026, Version 18", date: "November 2026 (as printed; no day given)",
  page_count: 6, size_bytes: 315522, sha256: "c1ca6cddf9d8ee77c33618391be7b6dc195e1c925e29a21ece118314926d29bb", licence_status: "PENDING",
  extraction_status: "COMPLETED", embedding_status: "COMPLETED", review_status: "PENDING", verification_status: "UNVERIFIED", builtin: true,
  uploaded_at: null, progress: { stage: "done", done: 1, total: 1 }, errors: [], warnings: ["Built-in document."], stale: false, searchable: true,
  deletable: false, reprocessable: false,
};
const upload = (over: object) => ({
  ...BUILTIN, document_id: "policy-a-unspecified-1234", name: "policy-a.pdf", display_name: "Policy A", doc_type: "policy", version: "unspecified", date: "",
  builtin: false, deletable: true, reprocessable: true, uploaded_at: "2026-11-25T10:00:00Z", ...over,
});

describe("backend record mapping", () => {
  it("maps the built-in KFS and keeps it non-deletable and unverified", () => {
    const d = fromBackendRecord(BUILTIN);
    expect(d.name).toBe("FAB Personal Loan: Key Facts Statement (conventional)");
    expect(d.doc_type).toBe("Key Facts Statement");
    expect(d.deletable).toBe(false);
    expect(d.verification_status).toBe("UNVERIFIED");
    expect(d.ingestion.state).toBe("done");
    expect(d.pdf_url).toMatch(/personal-loan-en\.pdf$/);
  });
  it("shows 'Not provided' instead of 'unspecified' or an empty date", () => {
    const d = fromBackendRecord(upload({}));
    expect(d.version).toBe("Not provided");
    expect(d.date).toBe("Not provided");
  });
  it("has no PDF link for uploaded documents (backend serves none)", () => {
    expect(fromBackendRecord(upload({})).pdf_url).toBeNull();
  });
});

describe("ingestion state", () => {
  it("queued", () => expect(ingestionOf(upload({ extraction_status: "QUEUED", embedding_status: "PENDING", progress: { stage: "queued", done: 0, total: 3 } })).state).toBe("queued"));
  it("extracting reports progress up to 50%", () => {
    const i = ingestionOf(upload({ extraction_status: "PROCESSING", embedding_status: "PENDING", progress: { stage: "extracting", done: 2, total: 4 } }));
    expect(i).toMatchObject({ state: "processing", progress: 0.25 });
    expect(i.step).toMatch(/page 2 of 4/);
  });
  it("embedding reports progress from 50%", () => {
    const i = ingestionOf(upload({ extraction_status: "COMPLETED", embedding_status: "PROCESSING", progress: { stage: "embedding", done: 5, total: 10 } }));
    expect(i.progress).toBeCloseTo(0.75);
  });
  it("done, including completed with warnings", () => {
    expect(ingestionOf(upload({ extraction_status: "COMPLETED_WITH_WARNINGS", embedding_status: "COMPLETED" })).state).toBe("done");
  });
  it("failed carries the backend's plain-words error", () => {
    const i = ingestionOf(upload({ extraction_status: "FAILED", embedding_status: "FAILED", errors: [{ stage: "extract", message: "PDF has no text layer", at: "x" }] }));
    expect(i.state).toBe("failed");
    expect(i.error).toBe("PDF has no text layer");
  });
});

describe("error parsing and fallback", () => {
  it("reads the structured {detail:{error,message}} errors", () => {
    const e = parseErrorBody(409, { detail: { error: "duplicate_document", message: "Already in the library as 'x'." } }, "x");
    expect(e).toMatchObject({ status: 409, code: "duplicate_document", message: "Already in the library as 'x'." });
  });
  it("reads plain FastAPI string errors", () => {
    expect(parseErrorBody(404, { detail: "Not Found" }, "x")).toMatchObject({ status: 404, message: "Not Found", code: undefined });
  });

  afterEach(() => vi.unstubAllGlobals());
  const stub = (status: number, body: unknown) =>
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url.startsWith("/api/") ? new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })
        : new Response(readFileSync(resolve(__dirname, "../../public/snapshot", url.split("/snapshot/")[1]), "utf-8"), { status: 200, headers: { "Content-Type": "application/json" } })));

  it("a real 'not_found' document error is shown, NOT hidden by the mock", async () => {
    stub(404, { detail: { error: "not_found", message: "No document with that id." } });
    await expect(api.documentDetail("nope")).rejects.toThrow("No document with that id.");
  });
  it("a plain route-not-found 404 still falls back to the labelled mock", async () => {
    stub(404, { detail: "Not Found" });
    const r = await api.documents();
    expect(r.source).toBe("snapshot");
  });
  it("lists documents from the wrapped {documents, count} reply", async () => {
    stub(200, { documents: [BUILTIN, upload({})], count: 2 });
    const r = await api.documents();
    expect(r.source).toBe("api");
    expect(r.data.map((d) => d.document_id)).toEqual(["fab-pl-kfs-v18-2026-11", "policy-a-unspecified-1234"]);
  });
  it("sends the id as the delete confirmation", async () => {
    const f = vi.fn(async () => new Response(JSON.stringify({ deleted: true }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", f);
    await api.deleteDocument("policy-a-unspecified-1234");
    expect(f.mock.calls[0]).toEqual(["/api/documents/policy-a-unspecified-1234?confirm=policy-a-unspecified-1234", expect.objectContaining({ method: "DELETE" })]);
  });
});
