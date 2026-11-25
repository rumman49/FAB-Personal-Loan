import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import initSqlJs from "sql.js";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { setHistoryForTests } from "@/history";
import { HistoryStore } from "@/history/store";
import ChatPage from "@/pages/ChatPage";

let SQL: Awaited<ReturnType<typeof initSqlJs>>;
beforeAll(async () => {
  SQL = await initSqlJs({ wasmBinary: readFileSync(resolve(__dirname, "../../node_modules/sql.js/dist/sql-wasm.wasm")) as unknown as ArrayBuffer });
});

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("the chat sends the earlier messages of the same chat so follow-ups are understood", () => {
  beforeEach(() => setHistoryForTests({ store: new HistoryStore(new SQL.Database()), persistent: true }));
  afterEach(() => {
    vi.unstubAllGlobals();
    setHistoryForTests(null);
  });
  const bodies: { question: string; history?: { role: string; text: string }[]; session_id?: string }[] = [];
  const stub = () => {
    bodies.length = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url !== "/api/chat") return json({ detail: "x" }, 404);
      const b = JSON.parse(String(init?.body));
      bodies.push(b);
      return json({ answer: `answer to ${b.question}`, supported: true, citations: [] });
    }));
  };
  const send = async (text: string) => {
    await userEvent.type(await screen.findByLabelText("Your question"), text);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(`answer to ${text}`);
  };

  it("sends no history for the first question, then the customer's earlier questions for the next ones", async () => {
    stub();
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await send("What is the maximum loan amount?");
    await send("kya hai ye");
    await send("iske bare mai btao");
    expect(bodies[0]).toEqual({ question: "What is the maximum loan amount?", session_id: expect.any(String) });
    expect(bodies[1].session_id).toBe(bodies[0].session_id);     // same conversation = same server session
    expect(bodies[2].session_id).toBe(bodies[0].session_id);
    expect(bodies[1].history).toEqual([{ role: "user", text: "What is the maximum loan amount?" }]);
    expect(bodies[2].history).toEqual([{ role: "user", text: "What is the maximum loan amount?" }, { role: "user", text: "kya hai ye" }]);
  });

  it("a new chat starts with no history, and the assistant's own answers are never sent back", async () => {
    stub();
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await send("What is the processing fee?");
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    await send("kya hai ye");
    expect(bodies[1]).toEqual({ question: "kya hai ye", session_id: expect.any(String) });
    expect(bodies[1].session_id).not.toBe(bodies[0].session_id);   // a new chat is a new server session: nothing carries over
    expect(JSON.stringify(bodies)).not.toContain("answer to What is the processing fee?");
  });

  it("a CLARIFY reply is shown as a friendly question, not as an error or a blocked answer", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url === "/api/chat"
      ? json({ answer: "Aap kis topic ke baare mein poochh rahe hain?", supported: false, citations: [], status: "CLARIFY", refusal_reason: "clarify" }) : json({ detail: "x" }, 404)));
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await userEvent.type(await screen.findByLabelText("Your question"), "kya hai ye");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Which topic do you mean?")).toBeInTheDocument();
    expect(screen.getByText(/kis topic/)).toBeInTheDocument();
    expect(screen.queryByText(/No figures are shown/)).toBeNull();
  });
});
