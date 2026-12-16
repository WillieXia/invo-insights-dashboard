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
  status: string;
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
