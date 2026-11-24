import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { mockChat, normaliseStages } from "@/api/snapshot";
import type { ChatResponse, Fact } from "@/api/types";
import { AssistantMessage } from "@/pages/ChatPage";
import { VerificationBadge, valueOf } from "@/pages/FactsPage";
import { StageTable } from "@/pages/EvaluationPage";
import { isVerified } from "@/lib/utils";

const snap = (f: string) => JSON.parse(readFileSync(resolve(__dirname, "../../public/snapshot", f), "utf-8"));
const facts: Fact[] = snap("facts.json");

describe("snapshot chat (MOCK)", () => {
  it("answers from real fact text with a version and page citation", () => {
    const r = mockChat("What is the late payment fee?", facts, "November 2026, Version 18");
    expect(r.mock).toBe(true);
    expect(r.supported).toBe(true);
    expect(r.citations.length).toBeGreaterThan(0);
    for (const c of r.citations) {
      expect(c.document_version).toContain("Version 18");
      expect(c.page).toBeGreaterThanOrEqual(1);
      expect(c.quote).toBeTruthy();
    }
  });
  it("marks unrelated questions unsupported and invents nothing", () => {
    const r = mockChat("Who won the football match yesterday?", facts, "v");
    expect(r.supported).toBe(false);
    expect(r.answer).toBe("");
    expect(r.citations).toEqual([]);
  });
});

describe("evaluation normaliser (real stage files)", () => {
  const stages = normaliseStages(snap("stage_A.json"), snap("stage_B.json"), snap("stage_C.json"));
  it("passes through measured numbers unchanged", () => {
    const c = stages.find((s) => s.stage === "C")!;
    const raw = snap("stage_C.json").results[0];
    expect(c.rows).toHaveLength(snap("stage_C.json").results.length);
    expect(c.rows[0].metrics["hit@3"]).toBe(raw["hit@3"]);
    expect(c.rows[0].metrics.mrr).toBe(raw.mrr);
  });
  it("keeps caveats about what was not measured", () => {
    expect(stages.find((s) => s.stage === "C")!.caveats.join(" ")).toMatch(/Blocked|Not tested/);
  });
  it("renders a stage table", () => {
    render(<StageTable stage={stages[0]} />);
    expect(screen.getAllByText("MRR").length).toBeGreaterThan(0);
  });
});

describe("facts", () => {
  it("treats every real draft row as unverified", () => {
    expect(facts.length).toBe(95);
    expect(facts.every((f) => !isVerified(f.review_status))).toBe(true);
  });
  it("shows the unverified badge, never 'Verified', for drafts", () => {
    render(<VerificationBadge fact={facts[0]} />);
    expect(screen.getByText("Unverified draft")).toBeInTheDocument();
    expect(screen.queryByText("Verified")).toBeNull();
  });
  it("shows a verified badge only when review_status is VERIFIED", () => {
    render(<VerificationBadge fact={{ ...facts[0], review_status: "VERIFIED" }} />);
    expect(screen.getByText("Verified")).toBeInTheDocument();
  });
  it("never invents a value for empty fields", () => {
    expect(valueOf({ ...facts[0], value_text: "", value_numeric: "" })).toBe("—");
  });
});

describe("assistant message", () => {
  const base: ChatResponse = { answer: "", supported: false, citations: [] };
  it("clearly flags unsupported answers", () => {
    render(<AssistantMessage res={base} source="api" />);
    expect(screen.getByTestId("unsupported")).toHaveTextContent("Not supported by the document");
  });
  it("shows document name, version and page for citations", () => {
    const res: ChatResponse = { answer: "Up to AED 100.", supported: true, citations: [{ document_title: "Doc", document_version: "Version 18", page: 2 }] };
    render(
      <MemoryRouter>
        <AssistantMessage res={res} source="api" />
      </MemoryRouter>,
    );
    expect(screen.getByText("Doc")).toBeInTheDocument();
    expect(screen.getByText(/Version 18/)).toBeInTheDocument();
    expect(screen.getByText("Page 2")).toBeInTheDocument();
  });
});
