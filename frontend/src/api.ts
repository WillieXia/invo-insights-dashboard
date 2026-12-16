import type {
  CallRow,
  FilterOptions,
  Filters,
  Granularity,
  SourceOutcomes,
  Summary,
  VolumePoint,
} from "./types";

function toParams(filters: Filters, extra: Record<string, string> = {}): string {
  const params = new URLSearchParams();
  if (filters.from) params.set("from", filters.from);
  if (filters.to) params.set("to", filters.to);
  filters.sources.forEach((s) => params.append("source", s));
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
  const response = await fetch(path, { signal });
  if (!response.ok) {
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    throw new Error(errorMessage(body.detail, response.status));
  }
  return response.json() as Promise<T>;
}

export const api = {
  filterOptions: (includePseudo: boolean, signal?: AbortSignal) =>
    getJson<FilterOptions>(includePseudo ? "/api/filters?include_pseudo=true" : "/api/filters", signal),
  summary: (f: Filters, signal?: AbortSignal) =>
    getJson<Summary>(`/api/summary?${toParams(f)}`, signal),
  outcomesBySource: (f: Filters, signal?: AbortSignal) =>
    getJson<SourceOutcomes[]>(`/api/outcomes-by-source?${toParams(f)}`, signal),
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
