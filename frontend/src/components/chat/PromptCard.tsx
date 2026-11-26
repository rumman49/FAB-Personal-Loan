import { useEffect, useRef, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUp } from "lucide-react";
import { cn } from "@/lib/utils";

export const MAX_QUESTION = 500;
/** Fired (for example by Ctrl+K "New chat") to move the cursor into the question box. */
export const FOCUS_EVENT = "fab-focus-question";

/** The glass question box. Enter sends, Shift+Enter adds a line. `dir="auto"` makes Arabic type right to left as soon as it is typed. */
export function PromptCard({ value, onChange, onSubmit, busy, hero = false }: { value: string; onChange: (v: string) => void; onSubmit: () => void; busy: boolean; hero?: boolean }) {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  useEffect(() => {
    const focus = () => ref.current?.focus();
    window.addEventListener(FOCUS_EVENT, focus);
    return () => window.removeEventListener(FOCUS_EVENT, focus);
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!busy && value.trim()) onSubmit();
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!busy && value.trim()) onSubmit();
    }
  };

  return (
    <form onSubmit={submit} className={cn("glass w-full rounded-2xl p-3 transition-shadow focus-within:shadow-[0_0_0_2px_var(--glass-border),0_16px_45px_-10px_var(--glow)]", hero ? "sm:p-4" : "")}>
      <textarea
        ref={ref}
        id="q"
        aria-label="Your question"
        dir="auto"
        rows={hero ? 2 : 1}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKey}
        maxLength={MAX_QUESTION}
        autoComplete="off"
        disabled={busy}
        placeholder="Ask about fees, rates, salary or tenor, in English, Hinglish or Arabic…"
        className="block max-h-40 w-full resize-none bg-transparent px-1 py-1 text-sm leading-relaxed text-ink outline-none placeholder:text-muted disabled:opacity-60"
      />
      <div className="mt-2 flex items-center justify-between gap-3">
        <p className="text-[0.7rem] text-muted">
          {value.length > MAX_QUESTION - 100 ? <span className={value.length >= MAX_QUESTION ? "text-bad" : "text-warn"}>{value.length}/{MAX_QUESTION}</span> : "Enter to send · Shift+Enter for a new line"}
        </p>
        <button
          type="submit"
          aria-label="Send"
          disabled={busy || !value.trim()}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full accent-gradient text-white shadow-[0_4px_14px_var(--glow)] transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:scale-100 cursor-pointer"
        >
          <ArrowUp className="h-4 w-4" />
        </button>
      </div>
    </form>
  );
}
