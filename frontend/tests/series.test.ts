import assert from "node:assert/strict";
import { test } from "node:test";
import { movingAverage, zoomSlice } from "../src/series.ts";

const DAY = 86_400_000;
const day = (n: number) => new Date(Date.UTC(2026, 9, 1 + n)).toISOString();
const rows = [10, 20, 30, 40].map((v, i) => ({ bucket: day(i), v, other: 1 }));
const named = [10, 20, 30, 40].map((v, i) => ({ bucket: `b${i}`, v }));

test("a moving average uses a growing window at the start", () => {
  const out = movingAverage(rows, ["v"], 3, DAY);
  assert.deepEqual(
    out.map((r) => r.v),
    [10, 15, 20, 30],
  );
  assert.deepEqual(
    out.map((r) => r.other),
    [1, 1, 1, 1],
  );
});

test("the average never changes the input rows", () => {
  movingAverage(rows, ["v"], 2, DAY);
  assert.equal(rows[1].v, 20);
});

test("zooming keeps the selected buckets in either drag direction", () => {
  assert.deepEqual(
    zoomSlice(named, "b1", "b2").map((r) => r.bucket),
    ["b1", "b2"],
  );
  assert.deepEqual(
    zoomSlice(named, "b3", "b1").map((r) => r.bucket),
    ["b1", "b2", "b3"],
  );
  assert.equal(zoomSlice(named, "missing", "b1").length, 4);
});

test("buckets missing from the data count as zero so the label stays true", () => {
  const sparse = [0, 1, 4].map((n) => ({ bucket: day(n), v: 30 }));
  const out = movingAverage(sparse, ["v"], 3, DAY);
  assert.deepEqual(
    out.map((r) => r.v),
    [30, 30, 10],
  );
});
