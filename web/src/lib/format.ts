import type { Action, Confidence, Horizon, Lean } from "./types";

const locale = "en-GB";

export function money(v: number | null | undefined): string {
  if (v == null) return "–";
  const digits = v >= 1000 ? 0 : v >= 10 ? 2 : 4;
  return v.toLocaleString(locale, { minimumFractionDigits: Math.min(digits, 2), maximumFractionDigits: digits });
}

export function usd(v: number): string {
  return `$${v.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function tokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}k`;
  return String(n);
}

export function pct(v: number | null | undefined, signed = true): string {
  if (v == null) return "–";
  const s = Math.abs(v).toLocaleString(locale, { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  if (!signed) return `${s}%`;
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${s}%`;
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString(locale, { day: "numeric", month: "short" });
}

export function weekday(iso: string): string {
  return new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" });
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 2) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 36) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export const leanWord: Record<Lean, string> = { positive: "Leans positive", neutral: "Neutral", negative: "Leans negative" };
export const leanShort: Record<Lean, string> = { positive: "Positive", neutral: "Neutral", negative: "Negative" };
export const confWord: Record<Confidence, string> = { low: "Low confidence", medium: "Medium confidence", high: "High confidence" };
export const horizonWord: Record<Horizon, string> = { week: "1 week", month: "1 month" };
export const horizonLong: Record<Horizon, string> = { week: "this week", month: "this month" };

export const actionWord: Record<Action, string> = {
  consider_buying: "Consider buying",
  wait: "Wait",
  hold: "Hold",
  consider_adding: "Consider adding",
  consider_selling: "Consider selling",
};

/** warm = a reason to act on the upside, cool = a reason to get out, plain = no change. */
export const actionTone: Record<Action, "warm" | "cool" | "plain"> = {
  consider_buying: "warm",
  consider_adding: "warm",
  consider_selling: "cool",
  hold: "plain",
  wait: "plain",
};

export function oddsSentence(o: { calls: number; hits: number; rate: number | null } | null | undefined): string {
  if (!o || o.calls === 0) return "No calls like this have been scored yet, so there is no track record to go on.";
  if (o.calls < 5) return `Only ${o.calls} call${o.calls > 1 ? "s" : ""} like this scored so far, too few to judge.`;
  return `Past calls like this were right ${o.hits} of ${o.calls} times (${Math.round(o.rate ?? 0)}%).`;
}
