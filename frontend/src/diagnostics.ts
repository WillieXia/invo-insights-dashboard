import type { DiagnosticEvent, Diagnostics } from "./api-schema";

export const POLL_VISIBLE_MS = 15_000;
export const POLL_BACKGROUND_MS = 60_000;
export const RECENT_MS = 15 * 60 * 1000;

export type DiagState =
  | { kind: "loading" }
  | { kind: "ok"; data: Diagnostics; at: Date }
  | { kind: "unreachable"; message: string; at: Date; last: Diagnostics | null };

export type Tone = "loading" | "ok" | "degraded" | "down" | "unreachable";

export const KIND_LABELS: Record<DiagnosticEvent["kind"], string> = {
  retry: "Retry",
  pool_busy: "Pool busy",
  db_unavailable: "Database unavailable",
  server_error: "Server error",
};

export const SEVERITY_LABELS: Record<DiagnosticEvent["severity"], string> = {
  warning: "Warning",
  error: "Error",
};

export function toneOf(state: DiagState): Tone {
  if (state.kind === "loading") return "loading";
  if (state.kind === "unreachable") return "unreachable";
  return state.data.status;
}

export function lastKnown(state: DiagState): Diagnostics | null {
  if (state.kind === "ok") return state.data;
  if (state.kind === "unreachable") return state.last;
  return null;
}

export function recentCounts(
  events: readonly DiagnosticEvent[],
  nowIso: string,
  windowMs: number = RECENT_MS,
): { warnings: number; errors: number } {
  const now = Date.parse(nowIso);
  let warnings = 0;
  let errors = 0;
  for (const e of events) {
    if (now - Date.parse(e.at) > windowMs) continue;
    if (e.severity === "warning") warnings += 1;
    else errors += 1;
  }
  return { warnings, errors };
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

export function statusText(state: DiagState): { tone: Tone; title: string; detail: string } {
  const tone = toneOf(state);
  if (state.kind === "loading") return { tone, title: "Checking...", detail: "Contacting the diagnostics endpoint." };
  if (state.kind === "unreachable") {
    return { tone, title: "API unreachable", detail: `Could not load /api/diagnostics: ${state.message}` };
  }
  const d = state.data;
  if (d.status === "down") {
    return { tone, title: "Database down", detail: d.database.error ?? "The database health check failed." };
  }
  if (d.status === "degraded") {
    const { warnings, errors } = recentCounts(d.events, d.checked_at);
    return {
      tone,
      title: "Degraded",
      detail: `${plural(warnings, "warning")} and ${plural(errors, "error")} in the last 15 minutes.`,
    };
  }
  const latency = d.database.latency_ms === null ? "" : ` in ${formatMs(d.database.latency_ms)}`;
  return { tone, title: "All systems normal", detail: `Database responded${latency}. No incidents in the last 15 minutes.` };
}

export function hintLabel(state: DiagState): string | null {
  const tone = toneOf(state);
  if (tone === "degraded") return "Degraded";
  if (tone === "down") return "Database down";
  if (tone === "unreachable") return "API unreachable";
  return null;
}

export function formatMs(ms: number): string {
  return ms < 10 ? `${ms.toFixed(1)} ms` : `${Math.round(ms)} ms`;
}

export function formatUtc(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const date = d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  const time = d.toLocaleTimeString("en-GB", { hour12: false, timeZone: "UTC" });
  return `${date}, ${time} UTC`;
}

export function isDiagnostics(value: unknown): value is Diagnostics {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    (v.status === "ok" || v.status === "degraded" || v.status === "down") &&
    typeof v.checked_at === "string" &&
    typeof v.database === "object" &&
    v.database !== null &&
    typeof v.pool === "object" &&
    v.pool !== null &&
    typeof v.counters === "object" &&
    v.counters !== null &&
    Array.isArray(v.events)
  );
}
