import { ShieldAlert } from "lucide-react";
import type { ChatResponse, DataSource } from "@/api/types";
import { Badge } from "@/components/ui/primitives";
import { SourceBadge } from "@/components/shared";
import { FormattedAnswer } from "@/components/FormattedAnswer";
import { SourcesPanel } from "@/components/chat/SourcesPanel";
import { useDebug } from "@/lib/debug";
import { textDir } from "@/lib/lang";

// Backend refusal codes -> plain words. Unknown codes are made readable, never shown raw.
const REASONS: Record<string, string> = {
  not_stated_in_kfs: "Not stated in the Key Facts Statement",
  lost_or_stolen_card: "Card or fraud issue: contact the bank",
  loan_decision: "I can't make loan decisions",
};
// What happened, in customer words, by backend status. Used when the backend sends `status`; otherwise the code-based titles above apply.
const STATUS_TITLES: Record<string, string> = {
  CLARIFY: "Which topic do you mean?",
  NOT_STATED: "Not stated in the document",
  NOT_COVERED: "Not found in the document",
  SAFETY: "Card or fraud issue: contact the bank",
  REFUSED: "I can't help with that",
  OUT_OF_SCOPE: "Outside this document",
  GUARDRAIL_BLOCKED: "I couldn't give a checked answer",
  CITATION_BLOCKED: "I couldn't give a checked answer",
  LLM_UNAVAILABLE: "The answer service is unavailable",
  FACTS_NOT_VERIFIED: "Answers are on hold",
};
const UNAVAILABLE_HINT: Record<string, string> = {
  rate_limited: "Too many requests right now. Please wait a moment and try again.",
  timeout: "The answer service took too long. Please try again.",
  not_configured: "The answer service is not set up yet.",
  provider_error: "The answer service had a problem. Please try again in a moment.",
};
// The "nothing is shown because inventing could be wrong" note only fits when a draft was held back, not for plain "not stated" or refusals.
const SHOW_NO_FIGURES_NOTE = (status?: string) => !status || ["NOT_COVERED", "GUARDRAIL_BLOCKED", "CITATION_BLOCKED"].includes(status);

export const reasonTitle = (code?: string, status?: string) =>
  status && STATUS_TITLES[status]
    ? STATUS_TITLES[status]
    : !code ? "Not supported by the document" : REASONS[code] ?? code.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// [n] in an answer is the n-th retrieved evidence item; show customers its page instead of the number.
export const evidencePageMap = (res: ChatResponse): Record<number, number> | undefined =>
  res.evidence && res.evidence.length ? Object.fromEntries(res.evidence.map((e) => [e.n, e.page])) : undefined;

/** Developer-only block: status codes, timings and the evidence map. Hidden for normal users (see lib/debug.ts). */
function TechnicalDetails({ res, source }: { res: ChatResponse; source: DataSource }) {
  return (
    <details className="mt-3 rounded-lg border border-dashed border-line px-3 py-2 text-xs text-muted" data-testid="technical-details">
      <summary className="cursor-pointer font-medium">Technical details</summary>
      <dl className="mt-2 grid grid-cols-[7rem_1fr] gap-x-2 gap-y-1">
        <dt>Status</dt><dd>{res.status ?? "n/a"}</dd>
        <dt>Reason code</dt><dd>{res.refusal_reason ?? "none"}</dd>
        <dt>Answer kind</dt><dd>{res.answer_kind ?? "n/a"}</dd>
        <dt>Latency</dt><dd>{res.latency_ms !== undefined ? `${(res.latency_ms / 1000).toFixed(2)} s` : "n/a"}</dd>
        <dt>Session</dt><dd className="break-all font-mono">{res.session_id ?? "none"}</dd>
        <dt>Data source</dt><dd><SourceBadge source={source} /></dd>
        <dt>Evidence map</dt><dd className="break-all font-mono">{JSON.stringify(res.evidence ?? [])}</dd>
      </dl>
    </details>
  );
}

export function AssistantMessage({ res, source }: { res: ChatResponse; source: DataSource }) {
  const debug = useDebug();
  if (!res.supported) {
    // Real backend: `answer` holds the assistant's own refusal wording and `refusal_reason` a short code.
    const known = res.refusal_reason ? REASONS[res.refusal_reason] : undefined;
    const body = res.answer?.trim() || (!known && res.refusal_reason ? res.refusal_reason : "") || "The Key Facts Statement does not contain enough information to answer this question.";
    return (
      <div className="rounded-xl border border-warn/35 bg-warn-bg/70 p-4" data-testid="unsupported" dir={textDir(body)}>
        <div className="flex items-center gap-2 font-semibold text-warn">
          <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden /> {reasonTitle(res.refusal_reason, res.status)}
        </div>
        <div className="mt-2 text-ink"><FormattedAnswer text={body} /></div>
        {res.status === "LLM_UNAVAILABLE" && res.refusal_reason && UNAVAILABLE_HINT[res.refusal_reason] && (
          <p className="mt-2 text-sm text-ink">{UNAVAILABLE_HINT[res.refusal_reason]}</p>
        )}
        {SHOW_NO_FIGURES_NOTE(res.status) && (
          <p className="mt-2 text-xs text-muted">No figures are shown because inventing an answer could be wrong for a bank customer.</p>
        )}
        {res.mock && <Badge tone="warn" className="mt-2">MOCK lookup</Badge>}
        {debug && <TechnicalDetails res={res} source={source} />}
      </div>
    );
  }
  return (
    <div>
      <div dir={textDir(res.answer)}>
        <FormattedAnswer text={res.answer} hideSource={res.citations.length > 0} evidencePages={evidencePageMap(res)} />
      </div>
      <SourcesPanel res={res} />
      {res.notice && <p className="mt-2 text-xs text-muted" data-testid="answer-notice">{res.notice}</p>}
      {res.mock && (
        <div className="mt-3">
          <Badge tone="warn" title="The AI assistant backend is not connected. This is a keyword lookup, not a generated answer.">
            MOCK lookup, not the AI assistant
          </Badge>
        </div>
      )}
      {debug && <TechnicalDetails res={res} source={source} />}
    </div>
  );
}
