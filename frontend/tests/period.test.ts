import assert from "node:assert/strict";
import { test } from "node:test";
import { compareSummaries, delta, priorRange, shiftMonths, summaryDeltas } from "../src/period.ts";

test("7-day range compares against the 7 days before it", () => {
  assert.deepEqual(priorRange("7d", "2026-12-10", "2026-12-16", "2025-01-01"), {
    from: "2026-12-03",
    to: "2026-12-09",
    label: "vs prior 7 days",
  });
});

test("longer ranges compare against the preceding period of equal length", () => {
  const p30 = priorRange("30d", "2026-11-17", "2026-12-16", "2025-01-01");
  assert.equal(p30?.from, "2026-10-18");
  assert.equal(p30?.to, "2026-11-16");
  const p3m = priorRange("3m", "2026-09-17", "2026-12-16", "2024-01-01");
  assert.equal(p3m?.from, "2026-06-18");
  assert.equal(p3m?.label, "vs prior 3 months");
  assert.equal(priorRange("custom", "2026-12-01", "2026-12-10", "2025-01-01")?.from, "2026-11-21");
});

test("windows are whole days, so a partial latest day still counts as a full day", () => {
  assert.deepEqual(priorRange("7d", "2026-10-24", "2026-10-30", "2026-09-01T00:39:12Z"), {
    from: "2026-10-17",
    to: "2026-10-23",
    label: "vs prior 7 days",
  });
});

test("a prior window starting on the first data day is allowed even if data starts after midnight", () => {
  assert.equal(priorRange("30d", "2026-10-01", "2026-10-30", "2026-09-01T00:39:12Z")?.from, "2026-09-01");
});

test("no comparison when the prior window starts before the data", () => {
  assert.equal(priorRange("30d", "2026-11-17", "2026-12-16", "2026-11-01"), null);
  assert.equal(priorRange("7d", "", "2026-12-16", "2025-01-01"), null);
});

test("month shifts clamp to the end of shorter months", () => {
  assert.equal(shiftMonths("2026-03-31", 1), "2026-02-28");
});

test("percent and point deltas format with sign and direction", () => {
  assert.deepEqual(delta(12480, 11534, "percent"), { text: "+8.2%", direction: "up" });
  assert.deepEqual(delta(0.775, 0.802, "points"), { text: "-2.7 pts", direction: "down" });
  assert.deepEqual(delta(10, 10, "percent"), { text: "0.0%", direction: "flat" });
  assert.equal(delta(5, 0, "percent"), null);
});

test("summary deltas are empty without a prior period", () => {
  const s = { calls: 10, answered: 8, answer_rate: 0.8, booked: 3, qualified_leads: 2, booking_rate: 0.375, revenue: 100, revenue_per_call: 10 };
  assert.equal(summaryDeltas(s, null).calls, null);
  assert.equal(summaryDeltas(s, { ...s, calls: 0 }).revenue, null);
  assert.equal(summaryDeltas(s, { ...s, calls: 5 }).calls?.text, "+100.0%");
});

test("comparison explains why a delta is missing", () => {
  const s = { calls: 10, answered: 8, answer_rate: 0.8, booked: 3, qualified_leads: 0, booking_rate: 0.375, revenue: 100, revenue_per_call: 10 };
  assert.equal(compareSummaries(s, { status: "none" }).emptyText, "No prior data");
  assert.equal(compareSummaries(s, { status: "error" }).emptyText, "Comparison unavailable");
  const zero = compareSummaries(s, { status: "ok", summary: { ...s, calls: 0 } });
  assert.equal(zero.emptyText, "No prior calls");
  assert.equal(zero.deltas.calls, null);
  const ok = compareSummaries(s, { status: "ok", summary: { ...s, calls: 8 } });
  assert.equal(ok.deltas.calls?.text, "+25.0%");
  assert.equal(ok.deltas.qualified_leads, null);
  assert.equal(ok.emptyText, "No prior value");
});
