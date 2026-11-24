import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const pct = (v: number | undefined) => (v === undefined ? "n/a" : `${(v * 100).toFixed(1)}%`);
export const dec = (v: number | undefined) => (v === undefined ? "n/a" : v.toFixed(3));

/** Pretty-print snake_case field names. */
export const label = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** Only an explicit VERIFIED status counts as verified. Everything else is a draft. */
export const isVerified = (reviewStatus: string) => reviewStatus.toUpperCase() === "VERIFIED";

/** Colour for a status string. Green only for an explicit approval/verification; everything else is a caution. */
export function statusTone(status: string): "ok" | "warn" | "bad" | "neutral" {
  const u = status.toUpperCase();
  if (/^(VERIFIED|APPROVED)/.test(u)) return "ok";
  if (/FAIL|ERROR|REJECT/.test(u)) return "bad";
  if (/WARNING/.test(u)) return "warn";
  if (/NOT |PENDING|UNVERIFIED|DRAFT|MOCK/.test(u)) return "warn";
  return "neutral";
}
