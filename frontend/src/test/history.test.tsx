import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import initSqlJs from "sql.js";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { FormattedAnswer, parseAnswer } from "@/components/FormattedAnswer";
import { setHistoryForTests } from "@/history";
import { HistoryStore, titleFrom } from "@/history/store";
import ChatPage, { AssistantMessage, reasonTitle } from "@/pages/ChatPage";
import type { ChatResponse } from "@/api/types";

let SQL: Awaited<ReturnType<typeof initSqlJs>>;
beforeAll(async () => {
  SQL = await initSqlJs({ wasmBinary: readFileSync(resolve(__dirname, "../../node_modules/sql.js/dist/sql-wasm.wasm")) as unknown as ArrayBuffer });
});

const resp = (over: Partial<ChatResponse> = {}): ChatResponse => ({ answer: "Up to AED 5 million[1].", supported: true, citations: [{ document_title: "KFS", document_version: "V18", page: 1 }], ...over });

describe("HistoryStore (real SQLite)", () => {
  it("stores conversations and messages in order, with the full assistant reply", () => {
    const s = new HistoryStore(new SQL.Database());
    const c = s.createConversation("What is the maximum loan amount?");
    s.addMessage(c.id, { role: "user", text: "What is the maximum loan amount?" });
    s.addMessage(c.id, { role: "assistant", text: "Up to AED 5 million", response: resp(), source: "api" });
    const msgs = s.getMessages(c.id);
    expect(msgs.map((m) => m.role)).toEqual(["user", "assistant"]);
    expect(msgs[1].response?.citations[0].page).toBe(1);
    expect(msgs[1].source).toBe("api");
    expect(s.listConversations()[0]).toMatchObject({ id: c.id, message_count: 2 });
  });

  it("lists the most recently active chat first", () => {
    const s = new HistoryStore(new SQL.Database());
    const a = s.createConversation("A", "2026-01-01T00:00:00Z");
    const b = s.createConversation("B", "2026-01-02T00:00:00Z");
    s.addMessage(a.id, { role: "user", text: "later message" }, "2026-01-03T00:00:00Z");
    expect(s.listConversations().map((c) => c.title)).toEqual(["A", "B"]);
    expect(b.id).not.toBe(a.id);
  });

  it("searches titles and message text, treating % and _ literally", () => {
    const s = new HistoryStore(new SQL.Database());
    const a = s.createConversation("fees");
    s.addMessage(a.id, { role: "user", text: "late payment fee of 2.10%" });
    s.createConversation("salary");
    expect(s.listConversations("late payment").map((c) => c.title)).toEqual(["fees"]);
    expect(s.listConversations("sal").map((c) => c.title)).toEqual(["salary"]);
    expect(s.listConversations("%")).toHaveLength(1); // only the message that really contains "%"
    expect(s.listConversations("zzz")).toEqual([]);
  });

  it("deleting a chat removes its messages; clearAll empties everything", () => {
    const db = new SQL.Database();
    const s = new HistoryStore(db);
    const a = s.createConversation("A");
    s.addMessage(a.id, { role: "user", text: "x" });
    s.deleteConversation(a.id);
    expect(db.exec("SELECT COUNT(*) FROM messages")[0].values[0][0]).toBe(0);
    s.createConversation("B");
    s.clearAll();
    expect(s.listConversations()).toEqual([]);
  });

  it("survives a save and reload of the database file", () => {
    let saved: Uint8Array | undefined;
    const s1 = new HistoryStore(new SQL.Database(), (b) => (saved = b));
    const c = s1.createConversation("Persist me");
    s1.addMessage(c.id, { role: "user", text: "hello" });
    expect(saved).toBeInstanceOf(Uint8Array);
    const s2 = new HistoryStore(new SQL.Database(saved));
    expect(s2.listConversations()[0].title).toBe("Persist me");
    expect(s2.getMessages(c.id)[0].text).toBe("hello");
  });

  it("is safe against SQL injection in text", () => {
    const s = new HistoryStore(new SQL.Database());
    const c = s.createConversation("x'); DROP TABLE messages;--");
    s.addMessage(c.id, { role: "user", text: "'; DELETE FROM conversations;--" });
    expect(s.listConversations()).toHaveLength(1);
    expect(s.getMessages(c.id)[0].text).toBe("'; DELETE FROM conversations;--");
  });

  it("shortens long titles", () => {
    expect(titleFrom("a".repeat(100))).toHaveLength(58);
    expect(titleFrom("   ")).toBe("New chat");
  });
});

describe("answer formatting", () => {
  it("splits paragraphs, bullets and a Source line", () => {
    const b = parseAnswer("First line.\n\n- one\n- two\nSource: KFS, page 1");
    expect(b.map((x) => x.type)).toEqual(["p", "ul", "source"]);
  });
  it("renders citation markers as small chips and figures in bold, without losing any wording", () => {
    render(<FormattedAnswer text="The maximum is Up to AED 5 million[1] and the fee is 2.10 % over 60 months." />);
    const box = screen.getByTestId("formatted-answer");
    expect(box.querySelector("sup")).toHaveTextContent("1");
    expect(within(box).getByText("AED 5 million")).toBeInTheDocument();
    expect(within(box).getByText("2.10 %")).toBeInTheDocument();
    expect(within(box).getByText("60 months")).toBeInTheDocument();
    expect(box.textContent?.replace(/ /g, " ")).toContain("The maximum is Up to AED 5 million1 and the fee is 2.10 % over 60 months.");   // figures use non-breaking spaces; the wording is unchanged
  });
  it("hides the duplicate Source line when citation cards are shown", () => {
    render(<MemoryRouter><AssistantMessage res={resp({ answer: "Answer.\nSource: KFS, V18, page 1" })} source="api" /></MemoryRouter>);
    expect(screen.queryByText(/^Source: KFS/)).toBeNull();
    expect(screen.getByText("Page 1")).toBeInTheDocument();
  });
  it("shows the assistant's own refusal wording with a plain title, not the raw code", () => {
    render(<AssistantMessage res={{ answer: "I can't tell you whether you would be approved.", supported: false, citations: [], refusal_reason: "loan_decision" }} source="api" />);
    expect(screen.getByText("I can't make loan decisions")).toBeInTheDocument();
    expect(screen.getByText(/I can't tell you whether you would be approved/)).toBeInTheDocument();
    expect(screen.queryByText("loan_decision")).toBeNull();
  });
  it("makes unknown refusal codes readable", () => {
    expect(reasonTitle("some_new_reason")).toBe("Some new reason");
    expect(reasonTitle(undefined)).toBe("Not supported by the document");
  });
});

describe("Chat page with history", () => {
  const snap = (f: string) => readFileSync(resolve(__dirname, "../../public/snapshot", f), "utf-8");
  beforeEach(() => {
    // a real backend that answers chat (the app never falls back to a mock answer any more); other /api paths are "not built" -> snapshot
    const jsonRes = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/chat") {
        const q = JSON.parse(String(init?.body)).question as string;
        return jsonRes({ answer: `The answer to: ${q} [1].`, supported: true, citations: [{ document_title: "KFS", document_version: "V18", page: 5 }] });
      }
      return url.startsWith("/api/") ? jsonRes({ detail: "Not Found" }, 404) : new Response(snap(url.split("/snapshot/")[1]), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    setHistoryForTests({ store: new HistoryStore(new SQL.Database()), persistent: true });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    setHistoryForTests(null);
  });
  const renderChat = () => render(<MemoryRouter><ChatPage /></MemoryRouter>);

  it("saves a conversation, lists it, reopens it with its citations, and deletes it", async () => {
    const view = renderChat();
    await userEvent.type(await screen.findByLabelText("Your question"), "What is the late payment fee?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    const list = await screen.findByTestId("conversation-list");
    await waitFor(() => expect(within(list).getByText("What is the late payment fee?")).toBeInTheDocument());
    await waitFor(() => expect(within(list).getByText(/2 messages/)).toBeInTheDocument());

    // a browser refresh: the chat that was open comes back by itself, with its answer and citations
    view.unmount();
    renderChat();
    const list2 = await screen.findByTestId("conversation-list");
    expect(await screen.findByTestId("formatted-answer")).toBeInTheDocument();
    // New chat empties the screen; the saved chat can still be reopened from the list
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    expect(screen.queryByTestId("formatted-answer")).toBeNull();
    await userEvent.click(await within(list2).findByText("What is the late payment fee?"));
    expect(await screen.findByTestId("formatted-answer")).toBeInTheDocument();
    expect(screen.getAllByText(/^Page \d$/).length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole("button", { name: /Delete chat: What is the late payment fee\?/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Delete$/ }));
    await waitFor(() => expect(screen.getByText("No saved chats yet.")).toBeInTheDocument());
    expect(screen.queryByTestId("formatted-answer")).toBeNull();
  });

  it("New chat clears the screen without deleting history", async () => {
    renderChat();
    await userEvent.type(await screen.findByLabelText("Your question"), "What is the maximum loan period?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByTestId("formatted-answer");
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    expect(screen.queryByTestId("formatted-answer")).toBeNull();
    expect(within(screen.getByTestId("conversation-list")).getByText("What is the maximum loan period?")).toBeInTheDocument();
  });

  it("warns when the browser cannot save history", async () => {
    setHistoryForTests({ store: new HistoryStore(new SQL.Database()), persistent: false });
    renderChat();
    expect(await screen.findByText(/blocked storage/)).toBeInTheDocument();
  });
});
