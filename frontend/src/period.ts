import type { SpendKey, SpendMetrics } from "./spend";
import type { KpiSummary, SourceOutcomes } from "./types";

const DAY_MS = 86_400_000;

export function shiftDate(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) - days * DAY_MS).toISOString().slice(0, 10);
}

export function shiftMonths(date: string, months: number): string {
  const [y, m, d] = date.split("-").map(Number);
  const target = new Date(Date.UTC(y, m - 1 - months, 1));
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(d, lastDay));
  return target.toISOString().slice(0, 10);
}

export interface PriorRange {
  from: string;
  to: string;
  label: string;
}

export interface ComparisonWindows {
  currentTo: string;
  prior: PriorRange | null;
}

export function comparisonWindows(
  from: string,
  to: string,
  earliest: string,
  latest?: string,
): ComparisonWindows | null {
  if (!from || !to) return null;
  const days = Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS) + 1;
  const partial = latest !== undefined && latest.slice(0, 10) === to;
  const cutoff = partial ? Date.parse(latest) + 1000 : null;
  const currentTo = cutoff === null ? to : new Date(cutoff).toISOString();
  const priorFrom = shiftDate(from, days);
  if (priorFrom < earliest.slice(0, 10)) return { currentTo, prior: null };
  const priorTo = cutoff === null ? shiftDate(to, days) : new Date(cutoff - days * DAY_MS).toISOString();
  return { currentTo, prior: { from: priorFrom, to: priorTo, label: `vs prior ${days} days` } };
}

export interface Delta {
  text: string;
  direction: "up" | "down" | "flat";
}

export type DeltaKind = "percent" | "points";

export function delta(current: number, prior: number, kind: DeltaKind): Delta | null {
  const change = kind === "points" ? (current - prior) * 100 : prior ? ((current - prior) / prior) * 100 : null;
  if (change === null || !Number.isFinite(change)) return null;
  const rounded = Math.round(change * 10) / 10;
  const direction = rounded > 0 ? "up" : rounded < 0 ? "down" : "flat";
  const sign = rounded > 0 ? "+" : rounded < 0 ? "-" : "";
  const unit = kind === "points" ? " pts" : "%";
  return { text: `${sign}${Math.abs(rounded).toFixed(1)}${unit}`, direction };
}

export type DeltaKey =
  | "calls"
  | "answered"
  | "answer_rate"
  | "booked"
  | "booking_rate"
  | "qualified_leads"
  | "revenue";

const KINDS: Record<DeltaKey, DeltaKind> = {
  calls: "percent",
  answered: "percent",
  answer_rate: "points",
  booking_rate: "points",
  booked: "percent",
  qualified_leads: "percent",
  revenue: "percent",
};

export function summaryDeltas(current: KpiSummary, prior: KpiSummary | null): Record<DeltaKey, Delta | null> {
  const keys = Object.keys(KINDS) as DeltaKey[];
  return Object.fromEntries(
    keys.map((k) => [k, prior && prior.calls ? delta(current[k], prior[k], KINDS[k]) : null]),
  ) as Record<DeltaKey, Delta | null>;
}

export type PriorResult =
  | { status: "ok"; summary: KpiSummary; rows: SourceOutcomes[] }
  | { status: "none" }
  | { status: "error" };

export interface Comparison {
  deltas: Record<DeltaKey, Delta | null>;
  emptyText: string;
}

export function compareSummaries(current: KpiSummary, prior: PriorResult): Comparison {
  if (prior.status === "none") return { deltas: summaryDeltas(current, null), emptyText: "No prior data" };
  if (prior.status === "error") return { deltas: summaryDeltas(current, null), emptyText: "Comparison unavailable" };
  if (prior.summary.calls === 0) return { deltas: summaryDeltas(current, null), emptyText: "No prior calls" };
  return { deltas: summaryDeltas(current, prior.summary), emptyText: "No prior value" };
}

const SPEND_KEYS: SpendKey[] = ["spend", "costPerCall", "costPerBooking", "roas"];

export function spendDeltas(current: SpendMetrics, prior: SpendMetrics | null): Record<SpendKey, Delta | null> {
  return Object.fromEntries(
    SPEND_KEYS.map((k) => {
      const now = current[k];
      const before = prior?.[k];
      return [k, now === null || before === null || before === undefined ? null : delta(now, before, "percent")];
    }),
  ) as Record<SpendKey, Delta | null>;
}
