import type { HeatCell, SourceQuality } from "./types";

export const BAND_LABELS = ["Under 30s", "30-60s", "1-2 min", "2-4 min", "4-6 min", "6+ min"];
export const DAYS_LABELS = ["Same day", "1", "2", "3", "4", "5", "6", "7", "8-14", "15-30", "30+"];
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function rate(part: number, whole: number): number | null {
  return whole > 0 ? part / whole : null;
}

export function formatHour(hour: number): string {
  const h = hour % 12 === 0 ? 12 : hour % 12;
  return `${h}${hour < 12 ? "am" : "pm"}`;
}

export interface Share {
  label: string;
  count: number;
  share: number;
}

export function toShares(rows: { label: string; count: number }[]): Share[] {
  const total = rows.reduce((a, r) => a + r.count, 0);
  return rows.map((r) => ({ ...r, share: total > 0 ? r.count / total : 0 }));
}

export const MIN_SLOT_CALLS = 20;
export const PRIOR_CALLS = 30;

export function smoothedRate(cell: HeatCell, average: number): number {
  return (cell.answered + PRIOR_CALLS * average) / (cell.calls + PRIOR_CALLS);
}

export function weakestSlot(cells: HeatCell[]): (HeatCell & { score: number }) | null {
  const calls = cells.reduce((a, c) => a + c.calls, 0);
  const average = rate(
    cells.reduce((a, c) => a + c.answered, 0),
    calls,
  );
  if (average === null) return null;
  const scored = cells
    .filter((c) => c.calls >= MIN_SLOT_CALLS)
    .map((c) => ({ ...c, score: smoothedRate(c, average) }))
    .sort((a, b) => a.score - b.score);
  return scored[0] ?? null;
}

export function poolWorth(sources: SourceQuality[], share: number): { pool: number; worth: number } {
  let pool = 0;
  let worth = 0;
  for (const s of sources) {
    const open = s.open_leads ?? 0;
    pool += open;
    const value = rate(s.revenue, s.booked);
    if (value !== null) worth += open * share * value;
  }
  return { pool, worth };
}
