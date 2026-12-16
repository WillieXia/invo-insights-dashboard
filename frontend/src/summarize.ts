import type { KpiSummary, SourceOutcomes } from "./types";

function rate(part: number, whole: number): number {
  return whole ? Math.round((part / whole) * 10_000) / 10_000 : 0;
}

export function summarize(rows: SourceOutcomes[]): KpiSummary {
  const totals = rows.reduce(
    (acc, r) => ({
      calls: acc.calls + r.total,
      answered: acc.answered + r.answered,
      booked: acc.booked + r.booked,
      qualified_leads: acc.qualified_leads + r.qualified_lead,
      revenue: acc.revenue + r.revenue,
    }),
    { calls: 0, answered: 0, booked: 0, qualified_leads: 0, revenue: 0 },
  );
  return {
    ...totals,
    revenue: Math.round(totals.revenue * 100) / 100,
    answer_rate: rate(totals.answered, totals.calls),
    booking_rate: rate(totals.booked, totals.answered),
    revenue_per_call: totals.calls ? Math.round((totals.revenue / totals.calls) * 100) / 100 : 0,
  };
}
