import assert from "node:assert/strict";
import { test } from "node:test";
import { formatUtc, hintLabel, isDiagnostics, recentCounts, statusText, toneOf } from "../src/diagnostics.ts";

const event = (id: number, at: string, severity: "warning" | "error", kind = "retry") => ({
  id,
  at,
  kind: kind as "retry",
  severity,
  path: "/api/breakdown",
  message: "connection failed, succeeded on retry (timeout)",
});

const diag = (overrides: Record<string, unknown> = {}) => ({
  status: "ok" as "ok" | "degraded" | "down",
  checked_at: "2026-12-16T12:00:00Z",
  started_at: "2026-12-16T08:00:00Z",
  database: { ok: true, latency_ms: 3.2, error: null as string | null },
  pool: { max_size: 10, size: 2, available: 1, waiting: 0, timeout_seconds: 5 },
  pool_history: [] as unknown[],
  pool_endpoints: [] as unknown[],
  counters: {
    requests: 10,
    failed_requests: 0,
    retries: 0,
    retries_recovered: 0,
    pool_busy: 0,
    db_unavailable: 0,
    server_error: 0,
  },
  events: [] as ReturnType<typeof event>[],
  ...overrides,
});

const at = new Date("2026-12-16T12:00:05Z");

test("maps backend status and reachability to a tone", () => {
  assert.equal(toneOf({ kind: "loading" }), "loading");
  assert.equal(toneOf({ kind: "ok", data: diag(), at }), "ok");
  assert.equal(toneOf({ kind: "ok", data: diag({ status: "degraded" }), at }), "degraded");
  assert.equal(toneOf({ kind: "ok", data: diag({ status: "down" }), at }), "down");
  assert.equal(toneOf({ kind: "unreachable", message: "HTTP 502", at, last: null }), "unreachable");
});

test("counts only recent warnings and errors", () => {
  const events = [
    event(3, "2026-12-16T11:59:00Z", "warning"),
    event(2, "2026-12-16T11:50:00Z", "error", "pool_busy"),
    event(1, "2026-12-16T11:30:00Z", "warning"),
  ];
  assert.deepEqual(recentCounts(events, "2026-12-16T12:00:00Z"), { warnings: 1, errors: 1 });
});

test("describes each status for the banner", () => {
  assert.equal(statusText({ kind: "ok", data: diag(), at }).title, "All systems normal");
  assert.match(statusText({ kind: "ok", data: diag(), at }).detail, /3\.2 ms/);
  const degraded = diag({ status: "degraded", events: [event(1, "2026-12-16T11:59:00Z", "warning")] });
  assert.equal(statusText({ kind: "ok", data: degraded, at }).detail, "1 warning and 0 errors in the last 15 minutes.");
  const down = diag({ status: "down", database: { ok: false, latency_ms: null, error: "connection refused" } });
  assert.deepEqual(statusText({ kind: "ok", data: down, at }), {
    tone: "down",
    title: "Database down",
    detail: "connection refused",
  });
  const unreachable = statusText({ kind: "unreachable", message: "Failed to fetch", at, last: null });
  assert.equal(unreachable.title, "API unreachable");
  assert.match(unreachable.detail, /Failed to fetch/);
});

test("shows a header hint only when something is wrong", () => {
  assert.equal(hintLabel({ kind: "loading" }), null);
  assert.equal(hintLabel({ kind: "ok", data: diag(), at }), null);
  assert.equal(hintLabel({ kind: "ok", data: diag({ status: "degraded" }), at }), "Degraded");
  assert.equal(hintLabel({ kind: "unreachable", message: "x", at, last: diag() }), "API unreachable");
});

test("formats timestamps in UTC", () => {
  assert.equal(formatUtc("2026-12-16T09:05:07.123Z"), "Dec 16, 09:05:07 UTC");
  assert.equal(formatUtc("not a date"), "not a date");
});

test("accepts only diagnostics-shaped payloads", () => {
  assert.equal(isDiagnostics(diag()), true);
  assert.equal(isDiagnostics({ detail: "Not Found" }), false);
  assert.equal(isDiagnostics(null), false);
  assert.equal(isDiagnostics({ ...diag(), status: "unknown" }), false);
});
