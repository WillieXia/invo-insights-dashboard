import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from fastapi import HTTPException, Query

from . import calls_meta
from .db import cursor, one

OUTCOMES = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]
UNATTRIBUTED = "Unattributed"
UNATTRIBUTED_ID = "unattributed"
SOURCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DEFAULT_WINDOW = timedelta(days=7)
MAX_WINDOW = timedelta(days=1096)
HOURLY_MAX_WINDOW = timedelta(days=31)
MAX_SOURCES = 20
MAX_LOCATIONS = 50


@dataclass(frozen=True)
class Filters:
    start: datetime
    end: datetime
    sources: tuple[str, ...]
    outcomes: tuple[str, ...]
    include_pseudo: bool = False
    locations: tuple[str, ...] = ()


def latest_call_time(include_pseudo: bool) -> datetime:
    with cursor() as cur:
        stored = calls_meta.stored(cur)
        if stored is not None:
            latest = stored["last_call" if include_pseudo else "last_real"]
        else:
            cur.execute(
                "SELECT max(started_at) AS latest FROM calls WHERE %(all)s OR NOT is_pseudo", {"all": include_pseudo}
            )
            latest = one(cur)["latest"]
    if latest is None:
        raise HTTPException(status_code=404, detail="no calls loaded")
    return latest


def _parse(value: str, name: str, exclusive_end: bool) -> datetime:
    try:
        if len(value) == 10:
            parsed = datetime.combine(date.fromisoformat(value), datetime.min.time(), tzinfo=UTC)
            return parsed + timedelta(days=1) if exclusive_end else parsed
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid {name}: {value!r}") from None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def get_filters(
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    source: list[str] = Query(default=[]),
    outcome: list[str] = Query(default=[]),
    location: list[str] = Query(default=[]),
    include_pseudo: bool = Query(False),
) -> Filters:
    bad = [o for o in outcome if o not in OUTCOMES]
    if bad:
        raise HTTPException(status_code=400, detail=f"unknown outcome: {bad[0]!r}")
    if len(source) > MAX_SOURCES:
        raise HTTPException(status_code=400, detail="too many sources")
    invalid = [s for s in source if not SOURCE_ID_PATTERN.match(s)]
    if invalid:
        raise HTTPException(status_code=400, detail=f"invalid source id: {invalid[0]!r}")
    if len(location) > MAX_LOCATIONS:
        raise HTTPException(status_code=400, detail="too many locations")
    invalid = [loc for loc in location if not SOURCE_ID_PATTERN.match(loc)]
    if invalid:
        raise HTTPException(status_code=400, detail=f"invalid location id: {invalid[0]!r}")

    end = _parse(to, "to", True) if to else latest_call_time(include_pseudo) + timedelta(seconds=1)
    start = _parse(from_, "from", False) if from_ else end - DEFAULT_WINDOW
    if start >= end:
        raise HTTPException(status_code=400, detail="from must be before to")
    if end - start > MAX_WINDOW:
        raise HTTPException(status_code=400, detail="date range too large")
    return Filters(
        start=start,
        end=end,
        sources=tuple(source),
        outcomes=tuple(outcome),
        include_pseudo=include_pseudo,
        locations=tuple(location),
    )
