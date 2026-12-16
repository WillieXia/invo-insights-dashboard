export const OUTCOMES = [
  "booked",
  "qualified_lead",
  "not_qualified",
  "missed",
  "voicemail",
  "unknown",
] as const;

export type Outcome = (typeof OUTCOMES)[number];

export const OUTCOME_LABELS: Record<Outcome, string> = {
  booked: "Booked",
  qualified_lead: "Qualified lead",
  not_qualified: "Not qualified",
  missed: "Missed",
  voicemail: "Voicemail",
  unknown: "Unknown",
};

export const OUTCOME_COLORS: Record<Outcome, string> = {
  booked: "#2e8b57",
  qualified_lead: "#2f6fb0",
  not_qualified: "#9aa0a6",
  missed: "#c0392b",
  voicemail: "#d4a017",
  unknown: "#cfd3d7",
};

export const RANGE_KEYS = ["7d", "30d", "3m", "6m", "1y", "custom"] as const;

export type RangeKey = (typeof RANGE_KEYS)[number];

export interface Filters {
  range: RangeKey;
  from: string;
  to: string;
  sources: string[];
  outcomes: Outcome[];
}

export interface SourceOption {
  id: string;
  name: string;
  channel: string;
}

export const SOURCE_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export interface FilterOptions {
  sources: SourceOption[];
  outcomes: Outcome[];
  min_date: string;
  max_date: string;
  max_window_days: number;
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

export type SourceOutcomes = {
  source_id: string;
  source: string;
  channel: string;
  total: number;
  answered: number;
  revenue: number;
} & Record<Outcome, number>;

export type KpiSummary = Omit<Summary, "start" | "end">;

export interface VolumePoint {
  bucket: string;
  calls: number;
  answered: number;
  booked: number;
}

export interface CallRow {
  call_id: string;
  started_at: string;
  duration_seconds: number;
  source_id: string;
  source: string;
  channel: string;
  office: string;
  outcome: Outcome;
  answered: boolean;
  revenue: number | null;
  agent_id: string | null;
}

export type Granularity = "hour" | "day";
