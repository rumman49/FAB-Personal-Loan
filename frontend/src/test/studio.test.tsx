import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "@/components/Layout";
import { ThemeProvider } from "@/lib/theme";
import ChatPage from "@/pages/ChatPage";
import { setHistoryForTests } from "@/history";
import { readDebug } from "@/lib/debug";
import { script, textDir } from "@/lib/lang";
import { fakeHistory } from "@/test/fakeHistory";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ANSWER = {
  answer: "The late payment fee is 2.10 % of the principal balance, with a minimum of AED 52.5 and a maximum of AED 210 [1].",
  supported: true, status: "ANSWERED", answer_kind: "PRODUCT_TERMS", latency_ms: 1234, refusal_reason: null, notice: null,
  citations: [{ document_title: "FAB Personal Loan: Key Facts Statement (conventional)", document_version: "November 2026, Version 18", page: 5, quote: "Instalment late payment fee: 2.10% ... maximum of AED 210" }],
  evidence: [{ n: 1, page: 5 }],
};

let chatBodies: any[] = [];
let deleted: string[] = [];
let chatResponder: () => Response = () => json(ANSWER);

function stubBackend() {
  chatBodies = [];
  deleted = [];
  chatResponder = () => json(ANSWER);
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/chat") {
      chatBodies.push(JSON.parse(String(init?.body)));
      return chatResponder();
    }
    if (url.startsWith("/api/sessions/") && init?.method === "DELETE") {
      deleted.push(decodeURIComponent(url.split("/api/sessions/")[1]));
      return json({ deleted: true });
    }
    if (url === "/api/documents") return json({ documents: [] });
    if (url === "/api/health") return json({ status: "ok", llm: { reachable: true }, index: { built: true } });
    return json({ detail: "Not Found" }, 404);
  }));
}

const page = (path = "/") =>
  render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<ChatPage />} />
            <Route path="settings" element={<p>settings page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </ThemeProvider>,
  );

const ask = async (text: string) => {
  await userEvent.type(await screen.findByLabelText("Your question"), text);
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
};

beforeEach(() => {
  setHistoryForTests(fakeHistory());
  stubBackend();
  localStorage.clear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  setHistoryForTests(null);
  localStorage.clear();
});

describe("language and direction", () => {
  it("Arabic is right-to-left; English and Hinglish stay left-to-right", () => {
    expect(textDir("ما هي رسوم المعالجة؟")).toBe("rtl");
    expect(textDir("What is the fee? [1]")).toBe("ltr");
    expect(textDir("Late fee kitni lagti hai?")).toBe("ltr");
    expect(textDir("AED 105")).toBe("ltr");
    expect(textDir("الرسوم هي AED 525 فقط")).toBe("rtl");
    expect(script("Late fee kitni lagti hai aur kya hai?")).toBe("hinglish");
    expect(script("ما هي الرسوم")).toBe("arabic");
  });
});

describe("the new studio shell", () => {
  it("shows the brand, navigation, the knowledge base card and the New chat button", async () => {
    page();
    expect(await screen.findByLabelText("Knowledge base")).toHaveTextContent("Version 18");
    const nav = screen.getByRole("navigation", { name: "Main" });
    for (const name of ["Chat Assistant", "Document Library"]) expect(within(nav).getByText(name)).toBeInTheDocument();
    for (const gone of ["Document Explorer", "Fact Table", "Evaluation", "System Settings"]) expect(within(nav).queryByText(gone)).toBeNull(); // developer pages need VITE_DEV_PAGES=1
    expect(screen.getAllByRole("button", { name: /New chat/ }).length).toBeGreaterThan(0);
    expect(screen.getByText("How can I help with your personal loan question?")).toBeInTheDocument();
  });

  it("a conversation appears in the sidebar after the first question", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    const list = await screen.findByTestId("conversation-list");
    expect(within(list).getByText("What is the late payment fee?")).toBeInTheDocument();
  });

  it("Ctrl+K starts a new chat and Ctrl+[ collapses the sidebar (and remembers it)", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await waitFor(() => expect(screen.queryByTestId("formatted-answer")).toBeNull());
    expect(screen.getByText("How can I help with your personal loan question?")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "[", ctrlKey: true });
    expect(await screen.findByRole("button", { name: "Expand sidebar" })).toBeInTheDocument();
    expect(localStorage.getItem("fab-sidebar-collapsed-v1")).toBe("1");
  });

  it("the language starters send a question in that language", async () => {
    page();
    await userEvent.click(await screen.findByText("Late fee kitni lagti hai?"));
    await screen.findByTestId("formatted-answer");
    expect(chatBodies[0].question).toBe("Late fee kitni lagti hai?");
  });

  it("Export is available only when there is a conversation and downloads a text file", async () => {
    const create = vi.fn(() => "blob:x");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: create, revokeObjectURL: () => {} }));
    page();
    const exportBtn = await screen.findByRole("button", { name: /Export/ });
    expect(exportBtn).toBeDisabled();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    expect(exportBtn).toBeEnabled();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await userEvent.click(exportBtn);
    expect(create).toHaveBeenCalled();
    const blob = (create.mock.calls as unknown as [Blob][])[0][0];
    expect(await blob.text()).toMatch(/You: What is the late payment fee\?[\s\S]*Assistant: The late payment fee is[\s\S]*Sources: FAB Personal Loan/);
  });
});

describe("session continuity with the backend", () => {
  it("sends the same session_id and the earlier questions with every request of a chat, and a fresh id after New chat", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    await ask("and what if I settle early?");
    await waitFor(() => expect(chatBodies).toHaveLength(2));
    expect(chatBodies[0].session_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(chatBodies[0].history).toBeUndefined();
    expect(chatBodies[1].session_id).toBe(chatBodies[0].session_id);
    expect(chatBodies[1].history).toEqual([{ role: "user", text: "What is the late payment fee?" }]);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await ask("What is the processing fee?");
    await waitFor(() => expect(chatBodies).toHaveLength(3));
    expect(chatBodies[2].session_id).not.toBe(chatBodies[0].session_id);
    expect(chatBodies[2].history).toBeUndefined();            // a new conversation has no memory of the old one
  });

  it("reopening a saved conversation continues under its own session id", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    const firstId = chatBodies[0].session_id;
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await userEvent.click(within(await screen.findByTestId("conversation-list")).getByText("What is the late payment fee?"));
    expect(await screen.findByTestId("formatted-answer")).toBeInTheDocument();
    await ask("tell me more");
    await waitFor(() => expect(chatBodies).toHaveLength(2));
    expect(chatBodies[1].session_id).toBe(firstId);
  });

  it("deleting a conversation also asks the server to forget its session", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    const id = chatBodies[0].session_id;
    await userEvent.click(screen.getByRole("button", { name: /Delete chat: What is the late payment fee\?/ }));
    await userEvent.click(screen.getByRole("button", { name: /^Delete$/ }));
    await waitFor(() => expect(deleted).toEqual([id]));
    expect(await screen.findByText("No saved chats yet.")).toBeInTheDocument();
  });
});

describe("errors and retry", () => {
  it("a failed question can be retried; the question is not shown twice and the session is kept", async () => {
    chatResponder = () => json({ detail: "x" }, 503);
    page();
    await ask("What is the late payment fee?");
    expect(await screen.findByText(/No offline or mock answer/)).toBeInTheDocument();
    chatResponder = () => json(ANSWER);
    await userEvent.click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findByTestId("formatted-answer")).toBeInTheDocument();
    expect(screen.getAllByText("What is the late payment fee?").filter((el) => el.tagName === "P")).toHaveLength(1);
    expect(screen.queryByText(/No offline or mock answer/)).toBeNull();
    expect(chatBodies).toHaveLength(2);
    expect(chatBodies[1].session_id).toBe(chatBodies[0].session_id);
    expect(chatBodies[1].history).toBeUndefined();                    // the retried question is not its own history
  });
});

describe("Arabic is displayed right to left", () => {
  it("the question, the answer and the sources use the right direction", async () => {
    chatResponder = () => json({ ...ANSWER, answer: "رسوم المعالجة هي 1.05 % من مبلغ القرض [1].", citations: [{ ...ANSWER.citations[0], quote: "Processing fee: 1.05%" }] });
    page();
    await ask("ما هي رسوم المعالجة؟");
    const answer = await screen.findByTestId("formatted-answer");
    expect(answer.parentElement).toHaveAttribute("dir", "rtl");    // the wrapper decides the direction explicitly (the formatter also uses dir=auto)
    expect(screen.getAllByText("ما هي رسوم المعالجة؟").find((el) => el.tagName === "P")).toHaveAttribute("dir", "rtl");      // the bubble (the sidebar title repeats it)
    expect(screen.getByLabelText("Your question")).toHaveAttribute("dir", "auto");
  });
  it("an English answer stays left to right", async () => {
    page();
    await ask("What is the late payment fee?");
    expect((await screen.findByTestId("formatted-answer")).parentElement).toHaveAttribute("dir", "ltr");
  });
});

describe("technical details are for developers only", () => {
  it("are hidden by default and shown only when switched on", async () => {
    const { unmount } = page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    expect(screen.queryByTestId("technical-details")).toBeNull();
    expect(screen.queryByText(/PRODUCT TERMS/)).toBeNull();
    expect(screen.queryByText(/1\.2 s/)).toBeNull();
    unmount();
    localStorage.setItem("fab-assistant-debug-v1", "1");
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    expect(screen.getByTestId("technical-details")).toHaveTextContent("PRODUCT_TERMS");
  });
  it("can be switched on from the address", () => {
    expect(readDebug("?debug=1")).toBe(true);
    expect(readDebug("")).toBe(false);
  });
});

describe("the sources panel", () => {
  it("lists every source with its page and reveals the exact quote when expanded", async () => {
    page();
    await ask("What is the late payment fee?");
    await screen.findByTestId("formatted-answer");
    const panel = screen.getByLabelText("Sources");
    expect(within(panel).getByText("Page 5")).toBeInTheDocument();
    expect(screen.queryByTestId("evidence-quote")).toBeNull();
    const toggle = within(panel).getByRole("button", { name: /Show evidence/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("evidence-quote")).toHaveTextContent("maximum of AED 210");
  });
  it("names the place for formats without pages and warns about OCR text", async () => {
    chatResponder = () => json({ ...ANSWER, citations: [{ document_title: "Acme Rates", document_version: "1.0", page: 2, locator: "Sheet Fees, table row 2 (Cheque book)", quote: "Cheque book: AED 75", document_id: "acme-1" }], evidence: [{ n: 1, page: 2, ocr: true }] });
    page();
    await ask("cheque book fee?");
    const panel = await screen.findByLabelText("Sources");
    const link = within(panel).getByText("Sheet Fees, table row 2 (Cheque book)");
    expect(link).toHaveAttribute("href", "/document?id=acme-1&page=2");
    await userEvent.click(within(panel).getByRole("button", { name: /Show evidence/ }));
    expect(within(panel).getByText(/read from a scanned page by OCR/)).toBeInTheDocument();
  });
});
