import assert from "node:assert/strict";
import { test } from "node:test";
import { formatHour, poolWorth, rate, toShares, weakestSlot } from "../src/insights.ts";

test("helpers format hours and guard empty rates", () => {
  assert.equal(formatHour(0), "12am");
  assert.equal(formatHour(13), "1pm");
  assert.equal(rate(1, 0), null);
  assert.equal(rate(1, 4), 0.25);
});

test("shares of a distribution add up to one", () => {
  const shares = toShares([
    { label: "a", count: 3 },
    { label: "b", count: 1 },
    { label: "c", count: 0 },
  ]);
  assert.equal(shares[0].share, 0.75);
  assert.equal(shares.reduce((a, s) => a + s.share, 0), 1);
});

test("an empty distribution has no shares", () => {
  assert.deepEqual(
    toShares([{ label: "a", count: 0 }]).map((s) => s.share),
    [0],
  );
});

test("the weakest slot ignores thin slots and leans on volume", () => {
  const cells = [
    { weekday: 1, hour: 9, calls: 200, answered: 160 },
    { weekday: 2, hour: 9, calls: 200, answered: 100 },
    { weekday: 3, hour: 3, calls: 2, answered: 0 },
  ];
  const worst = weakestSlot(cells);
  assert.equal(worst?.weekday, 2);
  assert.equal(weakestSlot([{ weekday: 1, hour: 1, calls: 3, answered: 0 }]), null);
});

test("the unbooked pool is valued at each source's average booking", () => {
  const sources = [
    { source_id: "a", source: "A", calls: 0, answered: 0, booked: 2, qualified_leads: 12, open_leads: 10, revenue: 400 },
    { source_id: "b", source: "B", calls: 0, answered: 0, booked: 0, qualified_leads: 6, open_leads: 5, revenue: 0 },
  ];
  assert.deepEqual(poolWorth(sources, 0.5), { pool: 15, worth: 1000 });
});
