// Frontend clean-up: slimmer sidebar, chat scope (built-in KFS vs uploaded documents), opening a saved chat from another page, plural counts.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "@/components/Layout";
import { ThemeProvider } from "@/lib/theme";
import ChatPage from "@/pages/ChatPage";
import { setHistoryForTests } from "@/history";
import { fakeHistory } from "@/test/fakeHistory";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const UPLOADED = { document_id: "acme-plan-1", name: "Acme Plan", display_name: "Acme Plan", version: "2.0", extraction_status: "DONE", embedding_status: "DONE", searchable: true, builtin: false };
let bodies: any[] = [];
let documents: unknown[] = [];

beforeEach(() => {
  bodies = [];
  documents = [];
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/chat") {
      bodies.push(JSON.parse(String(init?.body)));
      return json({ answer: "ok", supported: true, citations: [], status: "ANSWERED" });
    }
    if (url === "/api/documents") return json({ documents });
    if (url === "/api/health") return json({ status: "ok", llm: { reachable: true }, index: { built: true } });
    return json({ detail: "Not Found" }, 404);
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  setHistoryForTests(null);
});

const app = (path = "/") =>
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<ChatPage />} />
            <Route path="documents" element={<p>library page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );

describe("sidebar", () => {
  it("lists only the chat and the document library, plus saved conversations; developer pages are not in the normal build", async () => {
    setHistoryForTests(fakeHistory());
    app();
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(["Chat Assistant", "Document Library"]);
    expect(screen.queryByText("Fact Table")).toBeNull();
    expect(screen.queryByText("Evaluation")).toBeNull();
    expect(screen.queryByRole("link", { name: /Status/ })).toBeNull();
    expect(screen.getByText("Saved conversations")).toBeInTheDocument();
    expect(screen.getByLabelText("Knowledge base")).toHaveTextContent("Version 18");
  });
});

describe("chat scope", () => {
  it("is hidden until a document has been uploaded, and the built-in KFS is used by default (no document_ids sent)", async () => {
    setHistoryForTests(fakeHistory());
    app();
    await userEvent.type(await screen.findByLabelText("Your question"), "What is the fee?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(screen.queryByLabelText("Answer from")).toBeNull();
    expect(bodies[0].document_ids).toBeUndefined();
  });

  it("sends the chosen uploaded document's id so the backend answers only from it", async () => {
    documents = [UPLOADED];
    setHistoryForTests(fakeHistory());
    app();
    await userEvent.selectOptions(await screen.findByLabelText("Answer from"), "acme-plan-1");
    await userEvent.type(screen.getByLabelText("Your question"), "What is the monthly fee?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0].document_ids).toEqual(["acme-plan-1"]);
  });
});

describe("saved chats", () => {
  it("opening a saved chat while another page is showing goes back to the chat, and the count reads '1 message' / '2 messages'", async () => {
    const h = fakeHistory();
    const c = h.store.createConversation("Old question");
    h.store.addMessage(c.id, { role: "user", text: "Old question" });
    const c2 = h.store.createConversation("Second chat");
    h.store.addMessage(c2.id, { role: "user", text: "Second chat" });
    h.store.addMessage(c2.id, { role: "assistant", text: "an answer" });
    setHistoryForTests(h);
    app("/documents");
    expect(await screen.findByText("library page")).toBeInTheDocument();
    const list = await screen.findByTestId("conversation-list");
    expect(within(list).getByText(/· 1 message$/)).toBeInTheDocument();
    expect(within(list).getByText(/· 2 messages$/)).toBeInTheDocument();
    await userEvent.click(within(list).getByText("Old question"));
    await waitFor(() => expect(screen.queryByText("library page")).toBeNull());
    expect(screen.getAllByText("Old question").length).toBeGreaterThan(1);       // the question is now shown in the chat itself
  });

  it("after a refresh the chat that was open is reopened; New chat then forgets it", async () => {
    const h = fakeHistory();
    const c = h.store.createConversation("Kept question");
    h.store.addMessage(c.id, { role: "user", text: "Kept question" });
    localStorage.setItem("fab-active-chat-v1", c.id);
    setHistoryForTests(h);
    app();
    await waitFor(() => expect(screen.getAllByText("Kept question").length).toBeGreaterThan(1));
    await userEvent.click(screen.getAllByRole("button", { name: /New chat/ })[0]);
    await waitFor(() => expect(localStorage.getItem("fab-active-chat-v1")).toBeNull());
  });
});
