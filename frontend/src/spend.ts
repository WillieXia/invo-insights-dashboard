import type { Outcome, SourceOutcomes } from "./types";

export interface SpendTotals {
  spend: number;
  calls: number;
  booked: number;
  revenue: number;
}

export interface SpendMetrics extends SpendTotals {
  costPerCall: number | null;
  costPerBooking: number | null;
  roas: number | null;
}

export interface Validity {
  perCall: boolean;
  perBooking: boolean;
}

export function validity(outcomes: readonly Outcome[]): Validity {
  return { perCall: outcomes.length === 0, perBooking: outcomes.length === 0 || outcomes.includes("booked") };
}

function ratio(part: number, whole: number): number | null {
  return whole > 0 ? part / whole : null;
}

export function spendMetrics(totals: SpendTotals, valid: Validity): SpendMetrics {
  return {
    ...totals,
    costPerCall: valid.perCall ? ratio(totals.spend, totals.calls) : null,
    costPerBooking: valid.perBooking ? ratio(totals.spend, totals.booked) : null,
    roas: valid.perBooking ? ratio(totals.revenue, totals.spend) : null,
  };
}

export function paidTotals(rows: SourceOutcomes[]): SpendTotals {
  return rows
    .filter((r) => r.spend > 0)
    .reduce(
      (acc, r) => ({
        spend: acc.spend + r.spend,
        calls: acc.calls + r.total,
        booked: acc.booked + r.booked,
        revenue: acc.revenue + r.revenue,
      }),
      { spend: 0, calls: 0, booked: 0, revenue: 0 },
    );
}

export type SpendKey = "spend" | "costPerCall" | "costPerBooking" | "roas";

const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });

export function formatUsd(value: number | null, cents = false): string {
  if (value === null) return "n/a";
  return (cents ? usd2 : usd0).format(value);
}

export function formatRoas(value: number | null): string {
  return value === null ? "n/a" : `${value.toFixed(1)}×`;
}

export const LEAD_CALL =
  "A lead call is any inbound call that came from a paid campaign (search, social, display or referral ads), whatever happened next: answered or missed, booked or not.";

export const SPEND_HINTS = {
  spend:
    "Each campaign's daily budget × the time it was active in this range, from the start of its first call day to the end of its last, billed only up to the latest call in the data, so a partial day counts only the hours so far. Assumes the full budget was spent; actual billed spend may be lower. With an office filter, only those offices' share of each campaign's calls counts.",
  costPerCall: `Estimated ad spend ÷ lead calls. ${LEAD_CALL} This is what it costs in ads to win one, not a fee per call. Organic, direct and unattributed calls are excluded.`,
  costPerBooking: "Estimated ad spend ÷ appointments booked from lead calls (calls from paid campaigns). Lower is better.",
  roas: "Return on ad spend: booked revenue from lead calls ÷ estimated ad spend. 3.0× means $3 of booked revenue for every $1 of ads; below 1.0× the ads cost more than they brought in.",
} as const;
