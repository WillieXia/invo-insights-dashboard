from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Outcome = Literal["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
    latency_ms: float | None


class DatabaseCheck(BaseModel):
    ok: bool
    latency_ms: float | None
    error: str | None


class PoolState(BaseModel):
    max_size: int
    size: int
    available: int
    waiting: int
    timeout_seconds: float


class DiagnosticCounters(BaseModel):
    requests: int
    failed_requests: int
    retries: int
    retries_recovered: int
    pool_busy: int
    db_unavailable: int
    server_error: int


class DiagnosticEvent(BaseModel):
    id: int
    at: datetime
    kind: Literal["retry", "pool_busy", "db_unavailable", "server_error"]
    severity: Literal["warning", "error"]
    path: str | None
    message: str


class PoolMinute(BaseModel):
    at: datetime
    peak_in_use: int
    peak_waiting: int
    connections: int


class EndpointUse(BaseModel):
    path: str
    purpose: str
    connections: int
    avg_hold_ms: float
    max_hold_ms: float
    last_at: datetime


class RollupStatus(BaseModel):
    ok: bool
    message: str
    reconciled_at: datetime | None
    days_checked: int
    mismatched_days: list[date]
    reconcile_error: str | None


class Diagnostics(BaseModel):
    status: Literal["ok", "degraded", "down"]
    checked_at: datetime
    started_at: datetime
    database: DatabaseCheck
    rollup: RollupStatus
    pool: PoolState
    pool_history: list[PoolMinute]
    pool_endpoints: list[EndpointUse]
    counters: DiagnosticCounters
    events: list[DiagnosticEvent]


class SourceOption(BaseModel):
    id: str
    name: str
    channel: str


class LocationOption(BaseModel):
    id: str
    name: str
    timezone: str


class FilterOptions(BaseModel):
    sources: list[SourceOption]
    locations: list[LocationOption]
    outcomes: list[Outcome]
    min_date: datetime | None
    max_date: datetime | None
    max_window_days: int
    real_start: datetime | None
    has_pseudo: bool


class Summary(BaseModel):
    calls: int
    answered: int
    answer_rate: float
    booked: int
    qualified_leads: int
    booking_rate: float
    revenue: float
    revenue_per_call: float
    start: datetime
    end: datetime


class SourceOutcomes(BaseModel):
    source_id: str
    source: str
    channel: str
    total: int
    answered: int
    booked: int
    qualified_lead: int
    not_qualified: int
    missed: int
    voicemail: int
    unknown: int
    revenue: float
    spend: float


class OfficeMetrics(BaseModel):
    location_id: str
    name: str
    timezone: str
    calls: int
    answered: int
    booked: int
    qualified_leads: int
    missed: int
    revenue: float
    paid_booked: int
    paid_revenue: float
    spend: float
    agents: int


class VolumePoint(BaseModel):
    bucket: datetime
    calls: int
    answered: int
    booked: int
    qualified_lead: int
    not_qualified: int
    missed: int
    voicemail: int
    unknown: int


class HistoryPoint(BaseModel):
    bucket: datetime
    calls: int
    answered: int
    booked: int
    qualified_leads: int
    revenue: float
    paid_calls: int
    paid_booked: int
    paid_revenue: float
    spend: float


class SourceHistoryPoint(BaseModel):
    bucket: datetime
    source_id: str
    source: str
    calls: int
    answered: int
    booked: int
    qualified_leads: int


class CallRow(BaseModel):
    call_id: str
    started_at: datetime
    duration_seconds: int
    source_id: str
    source: str
    channel: str
    office: str
    outcome: Outcome
    answered: bool
    revenue: float | None
    agent_id: str | None
    is_pseudo: bool


class DurationSpread(BaseModel):
    outcome: Outcome
    calls: int
    mean: float
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float


class DurationBand(BaseModel):
    band: int
    calls: int
    booked: int


class SourceQuality(BaseModel):
    source_id: str
    source: str
    calls: int
    answered: int
    booked: int
    qualified_leads: int
    open_leads: int | None
    revenue: float


class HeatCell(BaseModel):
    weekday: int
    hour: int
    calls: int
    answered: int


class Followup(BaseModel):
    total: int
    callback_24h: int
    callback_7d: int
    booked_7d: int


class CountBucket(BaseModel):
    key: int
    count: int


class CallerSegment(BaseModel):
    is_returning: bool
    calls: int
    booked: int
    revenue: float


class ValueStats(BaseModel):
    bookings: int
    mean: float
    median: float


class AgentStat(BaseModel):
    agent_id: str
    calls: int
    booked: int
    revenue: float
    expected_booked: float
    median_duration: float


class Insights(BaseModel):
    duration: list[DurationSpread]
    duration_bands: list[DurationBand]
    sources: list[SourceQuality]
    heatmap: list[HeatCell]
    missed: Followup | None
    voicemail: Followup | None
    calls_to_book: list[CountBucket] | None
    days_to_book: list[CountBucket] | None
    segments: list[CallerSegment] | None
    value_bins: list[CountBucket]
    value_stats: ValueStats
    agents: list[AgentStat]
    estimated: bool
    journey_status: Literal["ready", "updating"]


class QualityCheck(BaseModel):
    check_name: str
    label: str
    severity: Literal["info", "warning", "error"]
    rows: int
    total: int
    detail: str
    loaded_at: datetime


class SourceQualityRate(BaseModel):
    source_id: str
    source: str
    calls: int
    flagged: int


class QualityFlag(BaseModel):
    flag: str
    rows: int


class DataQuality(BaseModel):
    checks: list[QualityCheck]
    by_source: list[SourceQualityRate]
    flags: list[QualityFlag]
