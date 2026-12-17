import type {
  DataQuality,
  CallRow,
  HistoryPoint,
  FilterOptions,
  Filters,
  Granularity,
  OfficeMetrics,
  SourceHistoryPoint,
  SourceOutcomes,
  Summary,
  VolumePoint,
} from "./types";
import { isDiagnostics } from "./diagnostics";
import type { Diagnostics } from "./api-schema";
import { requestLog } from "./requestLog";

function toParams(filters: Filters, extra: Record<string, string> = {}): string {
  const params = new URLSearchParams();
  if (filters.from) params.set("from", filters.from);
  if (filters.to) params.set("to", filters.to);
  filters.sources.forEach((s) => params.append("source", s));
  filters.locations.forEach((l) => params.append("location", l));
  filters.outcomes.forEach((o) => params.append("outcome", o));
  if (filters.pseudo) params.set("include_pseudo", "true");
  Object.entries(extra).forEach(([k, v]) => params.set(k, v));
  return params.toString();
}

function errorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((d: { msg?: unknown }) => (typeof d?.msg === "string" ? d.msg : JSON.stringify(d)));
    if (messages.length) return messages.join("; ");
  }
  return `Request failed (${status})`;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { signal });
  } catch (e) {
    if (!signal?.aborted) {
      const message = e instanceof Error ? e.message : String(e);
      requestLog.record({ path, status: null, message: `Network error: ${message}`, retryAfter: null });
    }
    throw e;
  }
  if (!response.ok) {
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    const message = errorMessage(body.detail, response.status);
    if (!signal?.aborted) {
      requestLog.record({ path, status: response.status, message, retryAfter: response.headers.get("Retry-After") });
    }
    throw new Error(`${message} (${path.split("?")[0]})`);
  }
  return response.json() as Promise<T>;
}

async function getDiagnostics(signal?: AbortSignal): Promise<Diagnostics> {
  const response = await fetch("/api/diagnostics", { signal, cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const body: unknown = await response.json().catch(() => null);
  if (!isDiagnostics(body)) throw new Error("unexpected response");
  return body;
}

export const api = {
  diagnostics: getDiagnostics,
  filterOptions: (includePseudo: boolean, signal?: AbortSignal) =>
    getJson<FilterOptions>(includePseudo ? "/api/filters?include_pseudo=true" : "/api/filters", signal),
  summary: (f: Filters, signal?: AbortSignal) =>
    getJson<Summary>(`/api/summary?${toParams(f)}`, signal),
  outcomesBySource: (f: Filters, signal?: AbortSignal) =>
    getJson<SourceOutcomes[]>(`/api/outcomes-by-source?${toParams(f)}`, signal),
  history: (f: Filters, granularity: Granularity, signal?: AbortSignal) =>
    getJson<HistoryPoint[]>(`/api/history?${toParams(f, { granularity })}`, signal),
  sourceHistory: (f: Filters, granularity: Granularity, signal?: AbortSignal) =>
    getJson<SourceHistoryPoint[]>(`/api/source-history?${toParams(f, { granularity })}`, signal),
  dataQuality: (signal?: AbortSignal) => getJson<DataQuality>("/api/data-quality", signal),
  offices: (f: Filters, signal?: AbortSignal) => getJson<OfficeMetrics[]>(`/api/offices?${toParams(f)}`, signal),
  volume: (f: Filters, granularity: Granularity, signal?: AbortSignal) =>
    getJson<VolumePoint[]>(`/api/volume?${toParams(f, { granularity })}`, signal),
  calls: (f: Filters, limit: number, cursor?: CallCursor, signal?: AbortSignal) =>
    getJson<CallRow[]>(
      `/api/calls?${toParams(f, {
        limit: String(limit),
        ...(cursor ? { before: cursor.before, before_id: cursor.beforeId } : {}),
      })}`,
      signal,
    ),
};

export interface CallCursor {
  before: string;
  beforeId: string;
}
