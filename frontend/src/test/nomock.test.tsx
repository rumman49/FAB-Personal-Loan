import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/http";
import { chatFailure } from "@/api";
import ChatPage from "@/pages/ChatPage";
import { setHistoryForTests } from "@/history";
import { fakeHistory } from "@/test/fakeHistory";

// A customer question is answered by the real backend or not at all. These tests make sure the offline keyword lookup ("MOCK") can never
// appear again unless someone sets VITE_DATA_MODE=snapshot on purpose.

describe("chatFailure explains why nothing was answered, in plain words", () => {
  it.each([[0], [502], [503], [504]])("status %i means the backend is unreachable or starting, and says no mock answer is shown", (status) => {
    const e = chatFailure(new ApiError(status, "x"));
    expect(e.message).toMatch(/NOT answered/);
    expect(e.message).toMatch(/No offline or mock answer/);
    expect((e as ApiError).code).toBe("backend_unreachable");
  });
  it("404/405 means the chat service is missing, never 'use the snapshot'", () => {
    expect(chatFailure(new ApiError(404, "x")).message).toMatch(/no chat service/);
    expect(chatFailure(new ApiError(405, "x")).message).toMatch(/No offline or mock answer/);
  });
  it("a timeout is reported as a timeout", () => {
    expect(chatFailure(new ApiError(408, "x")).message).toMatch(/took too long/);
  });
  it("a structured backend message is kept as it is (for example: the assistant is still starting)", () => {
    const e = new ApiError(503, "The assistant is still starting.", "assistant_not_ready");
    expect(chatFailure(e)).toBe(e);
  });
});

describe("the chat page never shows a mock answer when the backend fails", () => {
  beforeEach(() => setHistoryForTests(fakeHistory()));
  afterEach(() => {
    vi.unstubAllGlobals();
    setHistoryForTests(null);
  });
  const jsonRes = (status: number, body: unknown = { detail: "x" }) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  it.each([[404], [502], [503], [504]])("a %i from /api/chat shows an honest error, no answer card and no MOCK badge", async (status) => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.startsWith("/api/") ? jsonRes(status) : jsonRes(404))));
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await userEvent.type(await screen.findByLabelText("Your question"), "What is the processing fee?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/NOT answered|NOT answered/, { exact: false })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/No offline or mock answer/)).toBeInTheDocument());
    expect(screen.queryByText(/MOCK/)).toBeNull();
    expect(screen.queryByTestId("formatted-answer")).toBeNull();
  });

  it("a network failure is explained the same way", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await userEvent.type(await screen.findByLabelText("Your question"), "Early settlement fee kitna hai?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/No offline or mock answer/)).toBeInTheDocument();
    expect(screen.queryByText(/MOCK/)).toBeNull();
  });

  it("when Groq is the part that is down, the backend answer says so (not the mock)", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url === "/api/chat" ? jsonRes(200, { answer: "I couldn't produce a checked answer to this question. Please ask the bank.", supported: false, citations: [], status: "LLM_UNAVAILABLE", refusal_reason: "rate_limited" }) : jsonRes(404)));
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await userEvent.type(await screen.findByLabelText("Your question"), "What is the late payment fee?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("The answer service is unavailable")).toBeInTheDocument();
    expect(screen.getByText(/Too many requests/)).toBeInTheDocument();
    expect(screen.queryByText(/MOCK/)).toBeNull();
  });
});
