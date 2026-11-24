import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/api";
import { estimatePdfPages, FAB_DOC_ID, isPdfBytes, mockUpload, sha256Hex } from "@/api/snapshot";
import LibraryPage, { IngestionChip, validateFile } from "@/pages/LibraryPage";
import DocumentPage from "@/pages/DocumentPage";
import { statusTone } from "@/lib/utils";
import type { DocumentRecord } from "@/api/types";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const snapFile = (f: string) => JSON.parse(readFileSync(resolve(__dirname, "../../public/snapshot", f), "utf-8"));

// No backend: /api/* answers 404, snapshot files are served from disk. This is the "mock mode" path.
beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => (url.startsWith("/api/") ? json({ detail: "nope" }, 404) : json(snapFile(url.split("/snapshot/")[1])))),
  );
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:test", revokeObjectURL: () => {} }));
});
afterEach(() => vi.unstubAllGlobals());

const pdf = (name: string, body = "") =>
  new File([`%PDF-1.4\n1 0 obj\n<< /Type /Pages /Count 3 /Kids [] >>\nendobj\n${body}`], name, { type: "application/pdf" });

describe("pdf helpers", () => {
  it("detects PDFs by magic bytes", () => {
    expect(isPdfBytes(new TextEncoder().encode("%PDF-1.7 x"))).toBe(true);
    expect(isPdfBytes(new TextEncoder().encode("hello world"))).toBe(false);
  });
  it("estimates page count, or says unknown", () => {
    expect(estimatePdfPages(new TextEncoder().encode("%PDF-1.4 << /Type /Pages /Count 6 /Kids [] >>"))).toBe(6);
    expect(estimatePdfPages(new TextEncoder().encode("%PDF-1.4 nothing useful"))).toBeNull();
  });
  it("computes a correct SHA-256", async () => {
    const buf = new TextEncoder().encode("abc").buffer as ArrayBuffer;
    expect(await sha256Hex(buf)).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });
  it("rejects non-PDF and empty files", () => {
    expect(validateFile(new File(["x"], "a.txt", { type: "text/plain" }))).toMatch(/Only PDF/);
    expect(validateFile(new File([], "a.pdf", { type: "application/pdf" }))).toMatch(/empty/);
    expect(validateFile(pdf("ok.pdf"))).toBeUndefined();
  });
  it("only colours explicit approvals green", () => {
    expect(statusTone("PENDING (not approved)")).toBe("warn");
    expect(statusTone("NOT REVIEWED")).toBe("warn");
    expect(statusTone("VERIFIED")).toBe("ok");
  });
});

describe("mock upload", () => {
  it("never marks an upload verified or approved, never invents version/date, and rejects duplicates", async () => {
    const progress: number[] = [];
    const rec = await mockUpload(pdf("Policy A.pdf", "unique-A"), undefined, (f) => progress.push(f));
    expect(rec.version).toBe("Not provided");
    expect(rec.date).toBe("Not provided");
    expect(rec.review_status).toBe("NOT REVIEWED");
    expect(rec.licence_status).toMatch(/PENDING/);
    expect(rec.extraction_status).toMatch(/NOT EXTRACTED/);
    expect(rec.page_count).toBe(3);
    expect(rec.sha256).toMatch(/^[0-9a-f]{64}$/);
    expect(progress.at(-1)).toBe(1);
    await expect(mockUpload(pdf("Policy A copy.pdf", "unique-A"))).rejects.toThrow(/Duplicate/);
    await api.deleteDocument(rec.document_id);
  });
  it("rejects a fake PDF", async () => {
    await expect(mockUpload(new File(["not a pdf"], "x.pdf", { type: "application/pdf" }))).rejects.toThrow(/not a valid PDF/);
  });
  it("cannot delete the built-in FAB KFS", async () => {
    await expect(api.deleteDocument(FAB_DOC_ID)).rejects.toThrow(/cannot be deleted/);
  });
});

describe("Document Library page", () => {
  const renderLib = () => render(<MemoryRouter><LibraryPage /></MemoryRouter>);

  it("lists the real FAB KFS with status columns and labels mock mode", async () => {
    renderLib();
    expect(await screen.findByText("FAB Personal Loan: Key Facts Statement")).toBeInTheDocument();
    expect(screen.getByTestId("mock-banner")).toHaveTextContent(/Temporary mock/);
    expect(screen.getByText(/Version 18/)).toBeInTheDocument();
    expect(screen.getByText("PENDING (not approved)")).toBeInTheDocument();
  });

  it("filters with search and shows an empty state", async () => {
    renderLib();
    await screen.findByText("FAB Personal Loan: Key Facts Statement");
    await userEvent.type(screen.getByLabelText("Search documents"), "zzzz-no-match");
    expect(screen.getByText("No matching documents")).toBeInTheDocument();
  });

  it("uploads a PDF through the dialog and shows the new row as unreviewed", async () => {
    renderLib();
    await screen.findByText("FAB Personal Loan: Key Facts Statement");
    await userEvent.click(screen.getByRole("button", { name: /Upload Document/ }));
    fireEvent.change(await screen.findByTestId("file-input"), { target: { files: [pdf("Brochure.pdf", "unique-B")] } });
    await userEvent.click(screen.getByRole("button", { name: /^Upload \(1\)/ }));
    await waitFor(() => expect(screen.getByText("Uploaded")).toBeInTheDocument());
    await userEvent.click(screen.getByText("Close"));
    expect(await screen.findByText("Brochure")).toBeInTheDocument();
    expect(screen.getByText("NOT REVIEWED")).toBeInTheDocument();
  });

  it("shows an error for a non-PDF dropped file", async () => {
    renderLib();
    await screen.findByText("FAB Personal Loan: Key Facts Statement");
    await userEvent.click(screen.getByRole("button", { name: /Upload Document/ }));
    fireEvent.drop(await screen.findByTestId("dropzone"), { dataTransfer: { files: [new File(["x"], "notes.txt", { type: "text/plain" })] } });
    expect(await screen.findByText("Only PDF files can be uploaded.")).toBeInTheDocument();
  });

  it("requires typing the exact name before delete is enabled", async () => {
    const rec = await mockUpload(pdf("Delete me.pdf", "unique-C"));
    renderLib();
    await screen.findByText("Delete me");
    await userEvent.click(screen.getByRole("button", { name: "Delete Delete me" }));
    const confirm = await screen.findByRole("button", { name: /Delete document/ });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Type the document name/), "Delete me");
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    await waitFor(() => expect(screen.queryByText("Delete me")).toBeNull());
    expect(rec.document_id).toBeTruthy();
  });
});

describe("ingestion chip", () => {
  const base: DocumentRecord = {
    document_id: "d", name: "n", doc_type: "t", version: "v", date: "d", page_count: 1, sha256: "x",
    licence_status: "PENDING", extraction_status: "x", review_status: "NOT REVIEWED", pdf_url: "", ingestion: { state: "done" },
  };
  it("shows progress while processing", () => {
    render(<IngestionChip doc={{ ...base, ingestion: { state: "processing", progress: 0.4, step: "Embedding" } }} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByText("Embedding")).toBeInTheDocument();
  });
  it("shows the error when ingestion failed", () => {
    render(<IngestionChip doc={{ ...base, ingestion: { state: "failed", error: "Encrypted PDF" } }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Encrypted PDF");
  });
  it("does not call a finished ingestion 'verified'", () => {
    render(<IngestionChip doc={base} />);
    expect(screen.getByText("Ingested")).toBeInTheDocument();
    expect(screen.queryByText(/verified/i)).toBeNull();
  });
});

describe("Document Explorer", () => {
  it("shows the selected uploaded document, its status, and a no-text message", async () => {
    const rec = await mockUpload(pdf("Explorer doc.pdf", "unique-D"));
    render(
      <MemoryRouter initialEntries={[`/document?id=${rec.document_id}`]}>
        <DocumentPage />
      </MemoryRouter>,
    );
    expect(await screen.findByText(rec.sha256)).toBeInTheDocument();
    expect(screen.getAllByText("NOT EXTRACTED (mock: no backend)").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Extracted text" }));
    expect(await screen.findByTestId("no-text")).toBeInTheDocument();
    expect(screen.getByText(/No extracted figures exist for this document/)).toBeInTheDocument();
    await api.deleteDocument(rec.document_id);
  });
  it("defaults to the FAB KFS with its extracted figures", async () => {
    render(<MemoryRouter initialEntries={["/document"]}><DocumentPage /></MemoryRouter>);
    expect(await screen.findByText(snapFile("pages.json").meta.source_hash)).toBeInTheDocument();
    expect(await screen.findByText(/Figures cited from page 1/)).toBeInTheDocument();
  });
});
