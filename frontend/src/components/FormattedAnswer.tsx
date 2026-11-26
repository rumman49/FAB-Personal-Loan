import { Fragment, type ReactNode } from "react";

// Turns the assistant's plain-text answer into readable blocks. No HTML is ever injected: everything is React text.
// Nothing is added or removed from the wording, except that a trailing "Source: ..." line is hidden when
// the citation cards already show the same document, version and page.

export type Block = { type: "p"; text: string } | { type: "ul" | "ol"; items: string[] } | { type: "source"; text: string };

const BULLET = /^\s*(?:[-*•]|•)\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const SOURCE = /^\s*Sources?:\s*(.*)$/i;

export function parseAnswer(text: string): Block[] {
  const blocks: Block[] = [];
  let list: { type: "ul" | "ol"; items: string[] } | null = null;
  const flush = () => {
    if (list) blocks.push(list);
    list = null;
  };
  for (const raw of text.replace(/\r\n/g, "\n").split("\n")) {
    const line = raw.trim();
    if (!line) {
      flush();
      continue;
    }
    const heading = /^#{1,6}\s+(.*)$/.exec(line);          // markdown heading -> a bold line (never raw "###")
    if (heading) {
      flush();
      blocks.push({ type: "p", text: `**${heading[1].replace(/\*\*/g, "")}**` });
      continue;
    }
    const src = SOURCE.exec(line);
    if (src) {
      flush();
      blocks.push({ type: "source", text: src[1] });
      continue;
    }
    const b = BULLET.exec(line);
    const n = b ? null : NUMBERED.exec(line);
    const m = b ?? n;
    if (m) {
      const type = b ? "ul" : "ol";
      if (!list || list.type !== type) {
        flush();
        list = { type, items: [] };
      }
      list.items.push(m[1]);
      continue;
    }
    flush();
    blocks.push({ type: "p", text: line });
  }
  flush();
  return blocks;
}

// bold, citation markers like [1] or [1][3], and figures worth spotting quickly (amounts, percentages, periods)
const TOKEN =
  /(\*\*[^*]+\*\*|\[\d+\](?:\[\d+\])*|\bAED\s?[\d,]+(?:\.\d+)?(?:\s(?:million|thousand))?|\b\d+(?:\.\d+)?\s?%|\b\d+\s(?:months?|days?|years?)\b)/g;

// Light clean-up of what language models write, so nothing looks raw: "[1, 2]" -> "[1][2]", no gap before a marker ("fee [1]" -> "fee¹"),
// repeated markers collapsed, `code` and *emphasis* shown as plain text. Wording and figures are never changed.
export function tidyInline(text: string): string {
  return text
    .replace(/\[(\d+(?:\s*[,;]\s*\d+)+)\]/g, (_m, nums: string) => nums.split(/\s*[,;]\s*/).map((n) => `[${n}]`).join(""))
    .replace(/\s+(?=\[\d+\])/g, "")
    .replace(/(\[\d+\])\1+/g, "$1")
    .replace(/((?:\[\d+\])+)([.,;:])/g, "$2$1")
    .replace(/(\d)[ \t]+%/g, "$1\u00a0%")          // a figure never splits across lines: "1.05" + "%"
    .replace(/\b(AED)[ \t]+(?=\d)/g, "$1\u00a0")   // ... nor "AED" + "525"
    .replace(/`([^`]+)`/g, "$1")
    .replace(/(?<![*\w])\*(?!\*)([^*\n]+?)\*(?![*\w])/g, "$1");
}

export type InlineOptions = {
  /** evidence number -> page. When known, a marker shows the page ("p.3"), which means something to a customer; an evidence number does not. */
  pages?: Record<number, number>;
  /** When given, a marker already shown earlier in the same answer is not repeated. */
  seen?: Set<string>;
};

export function inline(raw: string, opts: InlineOptions = {}): ReactNode[] {
  const text = tidyInline(raw);
  return text.split(TOKEN).map((part, i) => {
    if (!part) return null;
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (/^\[\d+\]/.test(part)) {
      const nums = [...part.matchAll(/\d+/g)].map((m) => Number(m[0]));
      const labels = [...new Set(nums.map((n) => (opts.pages?.[n] !== undefined ? `p.${opts.pages[n]}` : String(n))))];
      const label = labels.join(",");
      if (opts.seen) {
        if (opts.seen.has(label)) return null;
        opts.seen.add(label);
      }
      return (
        <sup key={i} className="ml-0.5 whitespace-nowrap rounded bg-tint px-1 text-[0.65rem] font-semibold text-accent" aria-label={opts.pages ? `Source ${label}` : `Evidence ${nums.join(", ")}`}>
          {label}
        </sup>
      );
    }
    if (TOKEN.test(part)) {
      TOKEN.lastIndex = 0;
      return <strong key={i} className="font-semibold text-heading">{part}</strong>;
    }
    TOKEN.lastIndex = 0;
    return <Fragment key={i}>{part}</Fragment>;
  });
}

export function FormattedAnswer({ text, hideSource = false, evidencePages }: { text: string; hideSource?: boolean; evidencePages?: Record<number, number> }) {
  const blocks = parseAnswer(text).filter((b) => !(hideSource && b.type === "source"));
  const opts: InlineOptions = { pages: evidencePages, seen: evidencePages ? new Set<string>() : undefined };
  return (
    <div dir="auto" className="space-y-2.5 text-sm leading-relaxed" data-testid="formatted-answer">
      {blocks.map((b, i) => {
        if (b.type === "p") return <p key={i}>{inline(b.text, opts)}</p>;
        if (b.type === "source") return <p key={i} className="text-xs text-muted">Source: {b.text}</p>;
        const Tag = b.type;
        return (
          <Tag key={i} className={b.type === "ul" ? "list-disc space-y-1 pl-5" : "list-decimal space-y-1 pl-5"}>
            {b.items.map((it, j) => <li key={j}>{inline(it, opts)}</li>)}
          </Tag>
        );
      })}
    </div>
  );
}
