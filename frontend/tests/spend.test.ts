import assert from "node:assert/strict";
import { test } from "node:test";
import { spendDeltas } from "../src/period.ts";
import { paidTotals, spendMetrics, validity } from "../src/spend.ts";

const row = (overrides: Record<string, number | string>) => ({
  source_id: "s",
  source: "s",
  channel: "c",
  total: 0,
  answered: 0,
  revenue: 0,
  spend: 0,
  booked: 0,
  qualified_lead: 0,
  not_qualified: 0,
  missed: 0,
  voicemail: 0,
  unknown: 0,
  ...overrides,
});

test("paid totals skip sources without spend", () => {
  const totals = paidTotals([
    row({ total: 100, booked: 10, revenue: 5000, spend: 1000 }),
    row({ total: 50, booked: 5, revenue: 3000, spend: 0 }),
    row({ total: 20, booked: 2, revenue: 400, spend: 500 }),
  ] as never);
  assert.deepEqual(totals, { spend: 1500, calls: 120, booked: 12, revenue: 5400 });
  const m = spendMetrics(totals, validity([]));
  assert.equal(m.costPerCall, 12.5);
  assert.equal(m.costPerBooking, 125);
  assert.equal(m.roas, 3.6);
});

test("outcome filters hide ratios whose denominator they distort", () => {
  const totals = { spend: 1000, calls: 10, booked: 4, revenue: 4000 };
  assert.deepEqual(validity(["booked"]), { perCall: false, perBooking: true });
  const booked = spendMetrics(totals, validity(["booked"]));
  assert.equal(booked.costPerCall, null);
  assert.equal(booked.costPerBooking, 250);
  const missed = spendMetrics(totals, validity(["missed"]));
  assert.equal(missed.costPerBooking, null);
  assert.equal(missed.roas, null);
});

test("zero denominators and missing priors yield no value or delta", () => {
  const empty = spendMetrics({ spend: 0, calls: 0, booked: 0, revenue: 0 }, validity([]));
  assert.equal(empty.costPerCall, null);
  assert.equal(empty.roas, null);
  const current = spendMetrics({ spend: 1100, calls: 100, booked: 10, revenue: 3300 }, validity([]));
  const prior = spendMetrics({ spend: 1000, calls: 100, booked: 10, revenue: 4000 }, validity([]));
  const d = spendDeltas(current, prior);
  assert.equal(d.spend?.text, "+10.0%");
  assert.equal(d.costPerBooking?.direction, "up");
  assert.equal(d.roas?.text, "-25.0%");
  assert.equal(spendDeltas(current, null).spend, null);
  assert.equal(spendDeltas(current, empty).roas, null);
});
