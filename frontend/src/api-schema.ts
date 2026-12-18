export interface AgentStat {
  agent_id: string;
  calls: number;
  booked: number;
  revenue: number;
  expected_booked: number;
  median_duration: number;
}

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

export interface CallerSegment {
  is_returning: boolean;
  calls: number;
  booked: number;
  revenue: number;
}

export interface CountBucket {
  key: number;
  count: number;
}

export interface DataQuality {
  checks: QualityCheck[];
  by_source: SourceQualityRate[];
  flags: QualityFlag[];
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
  rollup: RollupStatus;
  pool: PoolState;
  pool_history: PoolMinute[];
  pool_endpoints: EndpointUse[];
  counters: DiagnosticCounters;
  events: DiagnosticEvent[];
}

export interface DurationBand {
  band: number;
  calls: number;
  booked: number;
}

export interface DurationSpread {
  outcome: "booked" | "qualified_lead" | "not_qualified" | "missed" | "voicemail" | "unknown";
  calls: number;
  mean: number;
  p10: number;
  p25: number;
  p50: number;
  p75: number;
  p90: number;
}

export interface EndpointUse {
  path: string;
  purpose: string;
  connections: number;
  avg_hold_ms: number;
  max_hold_ms: number;
  last_at: string;
}

export interface FilterOptions {
  sources: SourceOption[];
  locations: LocationOption[];
  outcomes: ("booked" | "qualified_lead" | "not_qualified" | "missed" | "voicemail" | "unknown")[];
  min_date: string | null;
  max_date: string | null;
  max_window_days: number;
  real_start: string | null;
  has_pseudo: boolean;
}

export interface Followup {
  total: number;
  callback_24h: number;
  callback_7d: number;
  booked_7d: number;
}

export interface Health {
  status: "ok" | "unavailable";
  database: "ok" | "unavailable";
  latency_ms: number | null;
}

export interface HeatCell {
  weekday: number;
  hour: number;
  calls: number;
  answered: number;
}

export interface HistoryPoint {
  bucket: string;
  calls: number;
  answered: number;
  booked: number;
  qualified_leads: number;
  revenue: number;
  paid_calls: number;
  paid_booked: number;
  paid_revenue: number;
  spend: number;
}

export interface Insights {
  duration: DurationSpread[];
  duration_bands: DurationBand[];
  sources: SourceQuality[];
  heatmap: HeatCell[];
  missed: Followup | null;
  voicemail: Followup | null;
  calls_to_book: CountBucket[] | null;
  days_to_book: CountBucket[] | null;
  segments: CallerSegment[] | null;
  value_bins: CountBucket[];
  value_stats: ValueStats;
  agents: AgentStat[];
  estimated: boolean;
  journey_status: "ready" | "updating";
}

export interface LocationOption {
  id: string;
  name: string;
  timezone: string;
}

export interface OfficeMetrics {
  location_id: string;
  name: string;
  timezone: string;
  calls: number;
  answered: number;
  booked: number;
  qualified_leads: number;
  missed: number;
  revenue: number;
  paid_booked: number;
  paid_revenue: number;
  spend: number;
  agents: number;
}

export interface PoolMinute {
  at: string;
  peak_in_use: number;
  peak_waiting: number;
  connections: number;
}

export interface PoolState {
  max_size: number;
  size: number;
  available: number;
  waiting: number;
  timeout_seconds: number;
}

export interface QualityCheck {
  check_name: string;
  label: string;
  severity: "info" | "warning" | "error";
  rows: number;
  total: number;
  detail: string;
  loaded_at: string;
}

export interface QualityFlag {
  flag: string;
  rows: number;
}

export interface RollupStatus {
  ok: boolean;
  message: string;
  reconciled_at: string | null;
  days_checked: number;
  mismatched_days: string[];
  reconcile_error: string | null;
}

export interface SourceHistoryPoint {
  bucket: string;
  source_id: string;
  source: string;
  calls: number;
  answered: number;
  booked: number;
  qualified_leads: number;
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
  spend: number;
}

export interface SourceQuality {
  source_id: string;
  source: string;
  calls: number;
  answered: number;
  booked: number;
  qualified_leads: number;
  open_leads: number | null;
  revenue: number;
}

export interface SourceQualityRate {
  source_id: string;
  source: string;
  calls: number;
  flagged: number;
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

export interface ValueStats {
  bookings: number;
  mean: number;
  median: number;
}

export interface VolumePoint {
  bucket: string;
  calls: number;
  answered: number;
  booked: number;
  qualified_lead: number;
  not_qualified: number;
  missed: number;
  voicemail: number;
  unknown: number;
}
