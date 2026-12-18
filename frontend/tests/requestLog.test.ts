import assert from "node:assert/strict";
import { test } from "node:test";
import { MAX_FAILURES, createRequestLog } from "../src/requestLog.ts";

const failure = (path: string, status: number | null = 503) => ({
  path,
  status,
  message: "database is busy, retry shortly",
  retryAfter: "2",
});

test("records failures newest first with time and id", () => {
  const log = createRequestLog(10, () => new Date("2026-12-16T10:00:00Z"));
  log.record(failure("/api/breakdown"));
  log.record(failure("/api/series", null));
  const entries = log.list();
  assert.equal(entries.length, 2);
  assert.equal(entries[0].path, "/api/series");
  assert.equal(entries[0].status, null);
  assert.equal(entries[1].path, "/api/breakdown");
  assert.equal(entries[1].at, "2026-12-16T10:00:00.000Z");
  assert.notEqual(entries[0].id, entries[1].id);
});

test("caps the log and drops the oldest entries", () => {
  const log = createRequestLog(3);
  for (let i = 0; i < 5; i++) log.record(failure(`/api/${i}`));
  assert.deepEqual(
    log.list().map((e) => e.path),
    ["/api/4", "/api/3", "/api/2"],
  );
  assert.equal(MAX_FAILURES, 100);
});

test("notifies subscribers and keeps snapshots stable between changes", () => {
  const log = createRequestLog();
  let calls = 0;
  const unsubscribe = log.subscribe(() => {
    calls += 1;
  });
  const before = log.list();
  assert.equal(log.list(), before);
  log.record(failure("/api/insights"));
  assert.notEqual(log.list(), before);
  log.clear();
  log.clear();
  assert.equal(calls, 2);
  assert.equal(log.list().length, 0);
  unsubscribe();
  log.record(failure("/api/insights"));
  assert.equal(calls, 2);
});
