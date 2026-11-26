import type { ReactNode } from "react";
import { AlertCircle, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/primitives";
import { Spinner } from "@/components/shared";
import { textDir } from "@/lib/lang";

export function UserBubble({ text }: { text: string }) {
  return (
    <div className="msg-in flex justify-end">
      <p dir={textDir(text)} className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-ee-md accent-gradient px-4 py-2.5 text-sm leading-relaxed text-white shadow-[0_6px_20px_-6px_var(--glow)]">
        {text}
      </p>
    </div>
  );
}

function Avatar() {
  return (
    <span aria-hidden className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full accent-gradient text-[0.62rem] font-bold text-white shadow-[0_4px_12px_-3px_var(--glow)]">
      FAB
    </span>
  );
}

export function AssistantBubble({ children }: { children: ReactNode }) {
  return (
    <div className="msg-in flex gap-2.5">
      <Avatar />
      <div className="glass min-w-0 max-w-[92%] rounded-2xl rounded-ss-md px-4 py-3 sm:max-w-[82%]">{children}</div>
    </div>
  );
}

export function ErrorBubble({ text, onRetry, busy }: { text: string; onRetry: () => void; busy: boolean }) {
  return (
    <AssistantBubble>
      <div className="flex items-start gap-2 text-sm text-bad" role="alert">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
        <span>Sorry, something went wrong: {text}. Please try again.</span>
      </div>
      <Button variant="outline" size="sm" className="mt-3" onClick={onRetry} disabled={busy}>
        <RotateCcw className="h-3.5 w-3.5" /> Try again
      </Button>
    </AssistantBubble>
  );
}

/** Shown while the backend searches the document and checks the answer. It says only what is true: the wait is one request, not separate steps. */
export function TypingIndicator() {
  return (
    <div className="msg-in flex items-center gap-2.5" role="status">
      <Avatar />
      <div className="glass flex items-center gap-3 rounded-2xl rounded-ss-md px-4 py-3 text-sm text-muted">
        <span className="flex gap-1" aria-hidden>
          <i className="typing-dot" /><i className="typing-dot" /><i className="typing-dot" />
        </span>
        <span>Looking in the Key Facts Statement…</span>
        <Spinner className="sr-only" />
      </div>
    </div>
  );
}
