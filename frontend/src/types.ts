export type { CallRow, FilterOptions, SourceOption, SourceOutcomes, Summary, VolumePoint } from "./api-schema";
import type { FilterOptions, Summary } from "./api-schema";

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
  pseudo: boolean;
}

export const SOURCE_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

export type KpiSummary = Omit<Summary, "start" | "end">;

export type LoadedOptions = FilterOptions & { min_date: string; max_date: string };

export function hasData(options: FilterOptions): options is LoadedOptions {
  return options.min_date !== null && options.max_date !== null;
}

export type Granularity = "hour" | "day";
