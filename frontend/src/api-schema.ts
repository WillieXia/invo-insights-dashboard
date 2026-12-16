export interface CallRow {
  call_id: string;
  started_at: string;
  duration_seconds: number;
  source_id: string;
  source: string;
  channel: string;
  office: string;
  outcome: "booked" | "qualified_lead" | "not_qualified" | "missed" | "voicemail" | "unknown";
  answered: boolean;
  revenue: number | null;
  agent_id: string | null;
  is_pseudo: boolean;
}

export interface DatabaseCheck {
  ok: boolean;
  latency_ms: number | null;
  error: string | null;
}

export interface DiagnosticCounters {
  requests: number;
  failed_requests: number;
  retries: number;
  retries_recovered: number;
  pool_busy: number;
  db_unavailable: number;
  server_error: number;
}

export interface DiagnosticEvent {
  id: number;
  at: string;
  kind: "retry" | "pool_busy" | "db_unavailable" | "server_error";
  severity: "warning" | "error";
  path: string | null;
  message: string;
}

export interface Diagnostics {
  status: "ok" | "degraded" | "down";
  checked_at: string;
  started_at: string;
  database: DatabaseCheck;
  pool: PoolState;
  counters: DiagnosticCounters;
  events: DiagnosticEvent[];
}

export interface FilterOptions {
  sources: SourceOption[];
  outcomes: ("booked" | "qualified_lead" | "not_qualified" | "missed" | "voicemail" | "unknown")[];
  min_date: string | null;
  max_date: string | null;
  max_window_days: number;
  real_start: string | null;
  has_pseudo: boolean;
}

export interface Health {
  status: "ok" | "unavailable";
  database: "ok" | "unavailable";
  latency_ms: number | null;
}

export interface PoolState {
  max_size: number;
  size: number;
  available: number;
  waiting: number;
  timeout_seconds: number;
}

export interface SourceOption {
  id: string;
  name: string;
  channel: string;
}

export interface SourceOutcomes {
  source_id: string;
  source: string;
  channel: string;
  total: number;
  answered: number;
  booked: number;
  qualified_lead: number;
  not_qualified: number;
  missed: number;
  voicemail: number;
  unknown: number;
  revenue: number;
}

export interface Summary {
  calls: number;
  answered: number;
  answer_rate: number;
  booked: number;
  qualified_leads: number;
  booking_rate: number;
  revenue: number;
  revenue_per_call: number;
  start: string;
  end: string;
}

export interface VolumePoint {
  bucket: string;
  calls: number;
  answered: number;
  booked: number;
}
