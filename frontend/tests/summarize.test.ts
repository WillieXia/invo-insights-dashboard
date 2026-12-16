import assert from "node:assert/strict";
import { test } from "node:test";
import { summarize } from "../src/summarize.ts";

const row = (overrides: Record<string, number | string>) => ({
  source: "s",
  channel: "c",
  total: 0,
  answered: 0,
  revenue: 0,
  booked: 0,
  qualified_lead: 0,
  not_qualified: 0,
  missed: 0,
  voicemail: 0,
  unknown: 0,
  ...overrides,
});

test("sums rows into KPI totals and rates", () => {
  const result = summarize([
    row({ total: 10, answered: 8, booked: 4, qualified_lead: 2, revenue: 1000.5 }),
    row({ total: 30, answered: 22, booked: 6, qualified_lead: 5, revenue: 2000.25 }),
  ] as never);
  assert.equal(result.calls, 40);
  assert.equal(result.answered, 30);
  assert.equal(result.booked, 10);
  assert.equal(result.qualified_leads, 7);
  assert.equal(result.revenue, 3000.75);
  assert.equal(result.answer_rate, 0.75);
  assert.equal(result.booking_rate, 0.3333);
  assert.equal(result.revenue_per_call, 75.02);
});

test("empty input yields zeros without dividing by zero", () => {
  const result = summarize([]);
  assert.equal(result.calls, 0);
  assert.equal(result.answer_rate, 0);
  assert.equal(result.booking_rate, 0);
  assert.equal(result.revenue_per_call, 0);
});
