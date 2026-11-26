import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { BookOpen, ChevronDown, ScanText } from "lucide-react";
import type { ChatResponse } from "@/api/types";
import { cn } from "@/lib/utils";
import { textDir } from "@/lib/lang";

/** Where a citation points: the readable place for non-PDF formats, else the page. */
export const placeOf = (c: ChatResponse["citations"][number]) => (c.locator && !/^page \d+$/i.test(c.locator) ? c.locator : `Page ${c.page}`);

/**
 * The evidence behind an answer. Collapsed: one line per source (document, version, page). Expanded: the exact text of the source that supports the answer.
 * Every source links to the document viewer at that page.
 */
export function SourcesPanel({ res }: { res: ChatResponse }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (res.citations.length === 0) return null;
  const ocr = res.evidence?.some((e) => e.ocr);
  return (
    <section className="mt-3 rounded-xl border border-line bg-tint/50" aria-label="Sources">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls={id}
        className="flex w-full items-center gap-2 px-3 py-2 text-start text-xs font-semibold text-heading cursor-pointer"
      >
        <BookOpen className="h-3.5 w-3.5 text-accent" aria-hidden />
        <span>Sources</span>
        <span className="rounded-full bg-tint-2 px-1.5 py-0.5 text-[0.65rem] text-heading">{res.citations.length}</span>
        <span className="ms-auto text-muted">{open ? "Hide evidence" : "Show evidence"}</span>
        <ChevronDown className={cn("h-3.5 w-3.5 text-muted transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      <ul className="space-y-1.5 px-3 pb-2.5" id={id}>
        {res.citations.map((c, i) => (
          <li key={i} className="text-xs">
            <p className="leading-snug text-heading">
              <span className="font-medium">{c.document_title}</span>
              <span className="text-muted"> · {c.document_version} · </span>
              <Link
                to={`/document?${c.document_id ? `id=${encodeURIComponent(c.document_id)}&` : ""}page=${c.page}`}
                className="whitespace-nowrap font-medium text-accent underline underline-offset-2"
              >
                {placeOf(c)}
              </Link>
            </p>
            {open && c.quote && (
              <blockquote dir={textDir(c.quote)} className="mt-1.5 rounded-lg border-s-2 border-accent bg-surface/60 px-2.5 py-1.5 text-muted" data-testid="evidence-quote">
                “{c.quote}”
              </blockquote>
            )}
          </li>
        ))}
      </ul>
      {open && ocr && (
        <p className="flex items-center gap-1.5 border-t border-line px-3 py-2 text-[0.7rem] text-warn">
          <ScanText className="h-3.5 w-3.5" aria-hidden /> Part of this evidence was read from a scanned page by OCR. Check the figures against the original.
        </p>
      )}
    </section>
  );
}
