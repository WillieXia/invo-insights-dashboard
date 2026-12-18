export type {
  AgentStat,
  CallerSegment,
  CountBucket,
  DataQuality,
  DurationBand,
  DurationSpread,
  Followup,
  HeatCell,
  Insights,
  QualityCheck,
  SourceQuality,
  SourceQualityRate,
  ValueStats,
  HistoryPoint,
  FilterOptions,
  LocationOption,
  OfficeMetrics,
  SourceOption,
  SourceHistoryPoint,
  SourceOutcomes,
  VolumePoint,
} from "./api-schema";
import type { FilterOptions } from "./api-schema";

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
  booked: "#10b981",
  qualified_lead: "#0ea5e9",
  not_qualified: "#94a3b8",
  missed: "#f43f5e",
  voicemail: "#f59e0b",
  unknown: "#cbd5e1",
};

export const OUTCOME_TEXT: Record<Outcome, string> = {
  booked: "#047857",
  qualified_lead: "#0369a1",
  not_qualified: "#475569",
  missed: "#be123c",
  voicemail: "#b45309",
  unknown: "#475569",
};

export const RANGE_KEYS = ["7d", "30d", "3m", "6m", "1y", "custom"] as const;

export type RangeKey = (typeof RANGE_KEYS)[number];

export interface Filters {
  range: RangeKey;
  from: string;
  to: string;
  sources: string[];
  locations: string[];
  outcomes: Outcome[];
  pseudo: boolean;
}

export const SOURCE_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export interface KpiSummary {
  calls: number;
  answered: number;
  answer_rate: number;
  booked: number;
  qualified_leads: number;
  booking_rate: number;
  revenue: number;
  revenue_per_call: number;
}

export type LoadedOptions = FilterOptions & { min_date: string; max_date: string };

export function hasData(options: FilterOptions): options is LoadedOptions {
  return options.min_date !== null && options.max_date !== null;
}

export type Granularity = "hour" | "day";
