from datetime import datetime
from typing import Literal

from pydantic import BaseModel

Outcome = Literal["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]


class Health(BaseModel):
    status: str


class SourceOption(BaseModel):
    id: str
    name: str
    channel: str


class FilterOptions(BaseModel):
    sources: list[SourceOption]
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


class VolumePoint(BaseModel):
    bucket: datetime
    calls: int
    answered: int
    booked: int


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
