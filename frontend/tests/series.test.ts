import assert from "node:assert/strict";
import { test } from "node:test";
import { movingAverage, zoomSlice } from "../src/series.ts";

const rows = [10, 20, 30, 40].map((v, i) => ({ bucket: `b${i}`, v, other: 1 }));

test("a moving average uses a growing window at the start", () => {
  const out = movingAverage(rows, ["v"], 3);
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
  movingAverage(rows, ["v"], 2);
  assert.equal(rows[1].v, 20);
});

test("zooming keeps the selected buckets in either drag direction", () => {
  assert.deepEqual(
    zoomSlice(rows, "b1", "b2").map((r) => r.bucket),
    ["b1", "b2"],
  );
  assert.deepEqual(
    zoomSlice(rows, "b3", "b1").map((r) => r.bucket),
    ["b1", "b2", "b3"],
  );
  assert.equal(zoomSlice(rows, "missing", "b1").length, 4);
});
