import userEvent from "@testing-library/user-event";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { ChatResponse } from "@/api/types";
import { FormattedAnswer, tidyInline } from "@/components/FormattedAnswer";
import { AssistantMessage, reasonTitle } from "@/pages/ChatPage";

// Answers below are written the way the live model writes them (checked against real backend answers on 2026-11-25).
const show = (res: Partial<ChatResponse>) =>
  render(<MemoryRouter><AssistantMessage res={{ answer: "", supported: false, citations: [], ...res }} source="api" /></MemoryRouter>);

describe("model wording is tidied, never rewritten", () => {
  it("tidyInline fixes markers and stray markdown only", () => {
    expect(tidyInline("The fee applies [1].")).toBe("The fee applies.[1]");
    expect(tidyInline("Both rows [1, 2] and more [3;4].")).toBe("Both rows[1][2] and more.[3][4]");
    expect(tidyInline("Same [1][1] twice")).toBe("Same[1] twice");
    expect(tidyInline("Use `AED 5` and *really* it")).toBe("Use AED 5 and really it");
    expect(tidyInline("2 * 3 stays and **bold** stays")).toBe("2 * 3 stays and **bold** stays");
    expect(tidyInline("AED 1,000 and 2.10 % unchanged")).toBe("AED\u00a01,000 and 2.10\u00a0% unchanged");      // only the spaces inside a figure become non-breaking
  });

  it("shows a multi-evidence marker as one small chip, with no raw brackets", () => {
    render(<FormattedAnswer text="The fee is AED 105 per deferment [1, 2]." />);
    const box = screen.getByTestId("formatted-answer");
    expect(box.querySelectorAll("sup")).toHaveLength(1);
    expect(box.querySelector("sup")).toHaveTextContent("1,2");
    expect(box.textContent).not.toMatch(/[[\]]/);
  });

  it("turns a markdown heading into a bold line and never shows the hashes or asterisks", () => {
    render(<FormattedAnswer text={"### Early settlement\nThe fee is *1.05 %* of the balance."} />);
    const box = screen.getByTestId("formatted-answer");
    expect(within(box).getByText("Early settlement").tagName).toBe("STRONG");
    expect(box.textContent).not.toMatch(/[#*]/);
    expect(box.textContent).toContain("The fee is 1.05\u00a0% of the balance.");
  });

  it("renders a real live answer cleanly: figures bold, marker attached, Source line hidden when cards are shown", () => {
    const res: Partial<ChatResponse> = {
      answer: "The early settlement fee is 1.05 % of the principal balance amount, subject to a maximum of AED 10,500 [1].\nSource: FAB Personal Loan: Key Facts Statement (conventional), November 2026, Version 18, page 5",
      supported: true, status: "ANSWERED", citations: [{ document_title: "FAB Personal Loan: Key Facts Statement (conventional)", document_version: "November 2026, Version 18", page: 5 }],
    };
    show(res);
    const box = screen.getByTestId("formatted-answer");
    expect(within(box).getByText("1.05 %")).toBeInTheDocument();
    expect(within(box).getByText("AED 10,500")).toBeInTheDocument();
    expect(box.textContent!.replace(/\u00a0/g, " ")).toBe("The early settlement fee is 1.05 % of the principal balance amount, subject to a maximum of AED 10,500.1");
    expect(screen.queryByText(/^Source:/)).toBeNull();
    expect(screen.getByText("Page 5")).toBeInTheDocument();
  });
});

describe("what the customer is told when there is no answer", () => {
  it("a plain 'not stated' reply is not presented as a blocked or invented answer", () => {
    show({ answer: "This is not stated in the Key Facts Statement. Please ask the bank for details.", status: "NOT_STATED", refusal_reason: "not_stated_in_kfs" });
    expect(screen.getByText("Not stated in the document")).toBeInTheDocument();
    expect(screen.getByText(/Please ask the bank for details/)).toBeInTheDocument();
    expect(screen.queryByText(/No figures are shown/)).toBeNull();
    expect(screen.queryByText(/not_stated_in_kfs/)).toBeNull();
  });

  it.each([["rate_limited", /Too many requests/], ["timeout", /took too long/], ["not_configured", /not set up yet/]])(
    "an unavailable answer service (%s) gets a plain hint and no technical code", (code, hint) => {
      show({ answer: "I couldn't produce a checked answer to this question. Please ask the bank.", status: "LLM_UNAVAILABLE", refusal_reason: code });
      expect(screen.getByText("The answer service is unavailable")).toBeInTheDocument();
      expect(screen.getByText(hint)).toBeInTheDocument();
      expect(screen.queryByText(code)).toBeNull();
    });

  it.each([["GUARDRAIL_BLOCKED", "wrong_product_figure"], ["CITATION_BLOCKED", "number_not_in_cited_evidence"]])(
    "a held-back draft (%s) says so in plain words and never shows the internal reason", (status, code) => {
      show({ answer: "I couldn't produce a checked answer to this question. Please ask the bank.", status, refusal_reason: code });
      expect(screen.getByText("I couldn't give a checked answer")).toBeInTheDocument();
      expect(screen.getByText(/No figures are shown/)).toBeInTheDocument();
      expect(screen.queryByText(code)).toBeNull();
    });

  it("safety, refusal and out-of-scope have their own titles", () => {
    expect(reasonTitle("lost_or_stolen_card", "SAFETY")).toBe("Card or fraud issue: contact the bank");
    expect(reasonTitle("loan_decision", "REFUSED")).toBe("I can't help with that");
    expect(reasonTitle("other_product", "OUT_OF_SCOPE")).toBe("Outside this document");
  });

  it("without a status the old code-based titles still apply", () => {
    expect(reasonTitle("loan_decision")).toBe("I can't make loan decisions");
    expect(reasonTitle(undefined)).toBe("Not supported by the document");
  });
});

describe("honesty notice", () => {
  it("shows the unverified-figures notice under an answer", () => {
    show({ answer: "The fee is AED 105 [1].", supported: true, status: "ANSWERED", notice: "Figures come from a draft fact table that has not been independently verified (second-person review is pending).",
           citations: [{ document_title: "KFS", document_version: "V18", page: 5 }] });
    expect(screen.getByTestId("answer-notice")).toHaveTextContent("not been independently verified");
  });
  it("shows nothing extra when there is no notice", () => {
    show({ answer: "The fee is AED 105 [1].", supported: true, citations: [{ document_title: "KFS", document_version: "V18", page: 5 }] });
    expect(screen.queryByTestId("answer-notice")).toBeNull();
  });
});


describe("citation chips show pages and are not repeated", () => {
  it("shows the page instead of the internal evidence number", () => {
    render(<FormattedAnswer text="The fee is AED 105 [2]." evidencePages={{ 1: 5, 2: 3 }} />);
    const sup = screen.getByTestId("formatted-answer").querySelector("sup");
    expect(sup).toHaveTextContent("p.3");
    expect(sup).toHaveAttribute("aria-label", "Source p.3");
  });
  it("shows one chip when every bullet cites the same page", () => {
    render(<FormattedAnswer text={"- Salary Transfer Loan: AED 7,000 [2].\n- New to Country Loan: AED 10,000 [2].\n- Fixed Deposit Loan: not stated [2]."} evidencePages={{ 2: 3 }} />);
    expect(screen.getByTestId("formatted-answer").querySelectorAll("sup")).toHaveLength(1);
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
  });
  it("keeps different pages and falls back to the number when no page is known", () => {
    render(<FormattedAnswer text="One [1]. Two [2]." evidencePages={{ 1: 5, 2: 3 }} />);
    expect([...screen.getByTestId("formatted-answer").querySelectorAll("sup")].map((s) => s.textContent)).toEqual(["p.5", "p.3"]);
  });
  it("puts the chip after the full stop, never before it", () => {
    render(<FormattedAnswer text="The fee is AED 105 [1]." evidencePages={{ 1: 5 }} />);
    expect(screen.getByTestId("formatted-answer").textContent!.replace(/\u00a0/g, " ")).toBe("The fee is AED 105.p.5");
  });
  it("a source line keeps title, version and page link together; the quote appears only when the evidence is expanded", async () => {
    show({ answer: "x [1].", supported: true, citations: [{ document_title: "FAB Personal Loan: Key Facts Statement (conventional)", document_version: "November 2026, Version 18", page: 3, quote: "Minimum salary requirement is AED 7,000" }] });
    const card = screen.getByLabelText("Sources").querySelector("li")!;
    expect(card.textContent).toContain("Key Facts Statement");
    expect(card.textContent).toContain("November 2026, Version 18");
    expect(within(card).getByText("Page 3")).toHaveAttribute("href", "/document?page=3");
    expect(screen.queryByTestId("evidence-quote")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Show evidence/ }));
    expect(screen.getByTestId("evidence-quote")).toHaveTextContent("Minimum salary requirement is AED 7,000");
  });
});


describe("figures stay on one line", () => {
  it("uses non-breaking spaces inside amounts and percentages, and changes nothing else", () => {
    expect(tidyInline("fee 2.10 % and AED 52.5 to AED 210")).toBe("fee 2.10\u00a0% and AED\u00a052.5 to AED\u00a0210");
    expect(tidyInline("AED and 5 %x")).toBe("AED and 5\u00a0%x");
  });
});
