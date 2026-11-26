import type { ReactNode } from "react";
import { BadgePercent, Banknote, Wallet } from "lucide-react";

// Starter questions are plain customer wording. They are NOT test questions and carry no expected answer.
export const SUGGESTIONS = [
  "What is the maximum loan amount?",
  "What is the minimum salary I need?",
  "What fees do I pay if I settle early?",
  "What is the late payment fee?",
  "What is the maximum loan period?",
  "Is the interest rate guaranteed?",
];

// The same question style in each supported language, so customers see they can write naturally.
const LANGUAGE_STARTERS = [
  { tag: "English", dir: "ltr" as const, q: "How long is the cooling-off period?" },
  { tag: "Hinglish", dir: "ltr" as const, q: "Late fee kitni lagti hai?" },
  { tag: "العربية", dir: "rtl" as const, q: "ما هي رسوم المعالجة؟" },
];

const DISCOVERY = [
  { icon: Wallet, title: "Fees and charges", badge: "Page 5", text: "Processing, late payment, early settlement and cancellation fees, with their minimums and maximums.", q: "What fees apply if I pay late or settle early?" },
  { icon: Banknote, title: "Eligibility and amounts", badge: "Pages 2-3", text: "How much you can borrow per product, the minimum salary and the length of service.", q: "What is the minimum salary and the maximum loan amount for the Salary Transfer Loan?" },
  { icon: BadgePercent, title: "Rates and tenor", badge: "Pages 1-3", text: "Fixed and variable rate types, what \"starting from\" means, and the loan period.", q: "Is the interest rate guaranteed, and can a variable rate change?" },
];

/** The empty-chat welcome: orb, headline, starter prompts, the question box (passed in), and three topic cards. */
export function Hero({ onPick, children }: { onPick: (q: string) => void; children: ReactNode }) {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col items-center px-4 py-8 text-center sm:py-12">
      <div className="orb mb-6" aria-hidden />
      <h1 className="font-display text-2xl font-semibold tracking-tight text-heading sm:text-3xl">How can I help with your personal loan question?</h1>
      <p className="mt-2 max-w-xl text-sm text-muted">
        Answers come only from FAB&apos;s Key Facts Statement, with the page they came from. This assistant cannot approve or reject a loan, and never asks for your OTP or PIN.
      </p>

      <div className="mt-5 flex flex-wrap justify-center gap-2" aria-label="Languages">
        {LANGUAGE_STARTERS.map((l) => (
          <button key={l.tag} type="button" onClick={() => onPick(l.q)} dir={l.dir} className="glass rounded-full px-3.5 py-1.5 text-xs font-semibold text-heading hover:-translate-y-0.5 transition-transform cursor-pointer" title={l.q}>
            <span className="text-accent">{l.tag}</span>
            <span className="text-muted"> · </span>
            <span>{l.q}</span>
          </button>
        ))}
      </div>

      <div className="mt-6 w-full">{children}</div>

      <div className="mt-4 flex flex-wrap justify-center gap-2">
        {SUGGESTIONS.map((s) => (
          <button key={s} type="button" onClick={() => onPick(s)} className="rounded-full border border-line bg-surface/70 px-3.5 py-1.5 text-sm text-heading hover:bg-tint cursor-pointer">
            {s}
          </button>
        ))}
      </div>

      <div className="mt-8 grid w-full gap-3 text-start sm:grid-cols-3">
        {DISCOVERY.map(({ icon: Icon, title, badge, text, q }) => (
          <button key={title} type="button" onClick={() => onPick(q)} className="glass flex flex-col gap-1.5 rounded-2xl p-4 text-start transition-transform hover:-translate-y-1 cursor-pointer">
            <span className="flex items-center justify-between gap-2">
              <span className="flex items-center gap-2 text-sm font-semibold text-heading"><Icon className="h-4 w-4 text-accent" aria-hidden /> {title}</span>
              <span className="shrink-0 whitespace-nowrap rounded-full bg-tint-2 px-2 py-0.5 text-[0.65rem] font-medium text-heading">{badge}</span>
            </span>
            <span className="text-xs leading-relaxed text-muted">{text}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
