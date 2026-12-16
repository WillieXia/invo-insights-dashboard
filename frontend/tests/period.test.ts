import assert from "node:assert/strict";
import { test } from "node:test";
import { compareSummaries, comparisonWindows, delta, shiftMonths, summaryDeltas } from "../src/period.ts";

const LATEST = "2026-10-30T02:22:51Z";

test("a range of complete days compares against the same number of days before it", () => {
  assert.deepEqual(comparisonWindows("2026-10-10", "2026-10-16", "2026-09-01", LATEST), {
    currentTo: "2026-10-16",
    prior: { from: "2026-10-03", to: "2026-10-09", label: "vs prior 7 days" },
  });
  const p30 = comparisonWindows("2026-11-17", "2026-12-16", "2025-01-01")?.prior;
  assert.equal(p30?.from, "2026-10-18");
  assert.equal(p30?.to, "2026-11-16");
  const p3m = comparisonWindows("2026-09-17", "2026-12-16", "2024-01-01")?.prior;
  assert.equal(p3m?.from, "2026-06-18");
  assert.equal(p3m?.label, "vs prior 91 days");
});

test("a partial latest day is compared with the same hours of the matching prior day", () => {
  assert.deepEqual(comparisonWindows("2026-10-24", "2026-10-30", "2026-09-01T00:39:12Z", LATEST), {
    currentTo: "2026-10-30T02:22:52.000Z",
    prior: { from: "2026-10-17", to: "2026-10-23T02:22:52.000Z", label: "vs prior 7 days" },
  });
  const w30 = comparisonWindows("2026-10-01", "2026-10-30", "2026-09-01T00:39:12Z", LATEST);
  assert.equal(w30?.currentTo, "2026-10-30T02:22:52.000Z");
  assert.equal(w30?.prior?.from, "2026-09-01");
  assert.equal(w30?.prior?.to, "2026-09-30T02:22:52.000Z");
});

test("no comparison when the prior window starts before the data", () => {
  assert.deepEqual(comparisonWindows("2026-11-17", "2026-12-16", "2026-11-01"), {
    currentTo: "2026-12-16",
    prior: null,
  });
  assert.equal(comparisonWindows("", "2026-12-16", "2025-01-01"), null);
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
  const zero = compareSummaries(s, { status: "ok", summary: { ...s, calls: 0 }, rows: [] });
  assert.equal(zero.emptyText, "No prior calls");
  assert.equal(zero.deltas.calls, null);
  const ok = compareSummaries(s, { status: "ok", summary: { ...s, calls: 8 }, rows: [] });
  assert.equal(ok.deltas.calls?.text, "+25.0%");
  assert.equal(ok.deltas.qualified_leads, null);
  assert.equal(ok.emptyText, "No prior value");
});
