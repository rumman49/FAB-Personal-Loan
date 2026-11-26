import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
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

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const answer = (text: string) => ({ answer: text, supported: true, citations: [{ document_title: "KFS", document_version: "V18", page: 5 }] });

describe("starting new chats never waits for a slow answer", () => {
  let release: () => void;
  beforeEach(() => {
    const gate = new Promise<void>((r) => (release = r));
    let calls = 0;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/health") return json({ status: "ok", llm: { reachable: true }, index: { built: true } });
      if (url === "/api/chat") {
        const q = JSON.parse(String(init?.body)).question as string;
        if (++calls === 1) await gate;                    // the FIRST question is slow; later ones answer at once
        return json(answer(`ANSWER TO: ${q}`));
      }
      return new Response("{}", { status: 404 });
    }));
    setHistoryForTests({ store: new HistoryStore(new SQL.Database()), persistent: true });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    setHistoryForTests(null);
  });

  it("lets you open a new chat while an answer is loading, keeps both chats, and files the late answer in its own chat", async () => {
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    const box = await screen.findByLabelText("Your question");
    await userEvent.type(box, "first slow question");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    const list = await screen.findByTestId("conversation-list");
    await within(list).findByText("first slow question");

    // while chat 1 is still loading: New chat must work, and the new chat must be usable
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    expect(screen.queryByText("first slow question", { selector: "[class*=rounded-xl], p, div" })).toBeNull();
    await userEvent.type(screen.getByLabelText("Your question"), "second question");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("ANSWER TO: second question")).toBeInTheDocument();

    // the slow answer arrives later: it must NOT appear in the chat the user is looking at
    release();
    await waitFor(() => expect(within(screen.getByTestId("conversation-list")).getAllByText(/2 messages/)).toHaveLength(2));
    expect(screen.queryByText("ANSWER TO: first slow question")).toBeNull();
    expect(screen.getAllByTestId("formatted-answer")).toHaveLength(1);

    // opening the first chat shows its answer
    await userEvent.click(within(screen.getByTestId("conversation-list")).getByText("first slow question"));
    expect(await screen.findByText("ANSWER TO: first slow question")).toBeInTheDocument();
  });

  it("only the chat that is waiting is blocked from sending another question", async () => {
    render(<MemoryRouter><ChatPage /></MemoryRouter>);
    await userEvent.type(await screen.findByLabelText("Your question"), "slow one");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByTestId("conversation-list");
    await userEvent.type(screen.getByLabelText("Your question"), "impatient follow-up");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();            // same chat, still waiting
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    await userEvent.type(screen.getByLabelText("Your question"), "fresh");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();              // a new chat is free
    release();
  });
});
