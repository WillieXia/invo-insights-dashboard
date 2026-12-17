import logging
import threading
from collections import Counter, deque
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from itertools import count

MAX_EVENTS = 200
MAX_MINUTES = 180
PURPOSES = {
    "/api/summary": "Headline numbers and the call funnel",
    "/api/outcomes-by-source": "Calls and outcomes per marketing source",
    "/api/history": "Calls and revenue over time",
    "/api/source-history": "Per-source calls over time (funnel expand)",
    "/api/insights": "Insights tab charts",
    "/api/data-quality": "Load audit shown in Diagnostics",
    "/api/offices": "Office map and spend",
    "/api/volume": "Call volume by hour",
    "/api/filters": "Filter dropdown options",
    "/api/calls": "Recent calls list",
}
RECENT = timedelta(minutes=15)
UNTRACKED_PATHS = {"/api/health", "/api/diagnostics"}

log = logging.getLogger("invo.api")
current_path: ContextVar[str | None] = ContextVar("current_path", default=None)

_lock = threading.Lock()
_events: deque[dict] = deque(maxlen=MAX_EVENTS)
_counters: Counter[str] = Counter()
_ids = count(1)
_minutes: dict[datetime, dict] = {}
_endpoints: dict[str, dict] = {}
started_at = datetime.now(UTC)


def record(kind: str, severity: str, message: str) -> None:
    path = current_path.get()
    event = {
        "id": next(_ids),
        "at": datetime.now(UTC),
        "kind": kind,
        "severity": severity,
        "path": path,
        "message": message,
    }
    with _lock:
        _events.appendleft(event)
        _counters[kind] += 1
    level = logging.ERROR if severity == "error" else logging.WARNING
    log.log(level, "%s on %s: %s", kind, path or "-", message)


def record_usage(path: str | None, hold_ms: float, in_use: int, waiting: int) -> None:
    now = datetime.now(UTC)
    minute = now.replace(second=0, microsecond=0)
    key = path or "(background)"
    with _lock:
        m = _minutes.setdefault(minute, {"peak_in_use": 0, "peak_waiting": 0, "connections": 0})
        m["peak_in_use"] = max(m["peak_in_use"], in_use)
        m["peak_waiting"] = max(m["peak_waiting"], waiting)
        m["connections"] += 1
        while len(_minutes) > MAX_MINUTES:
            del _minutes[min(_minutes)]
        e = _endpoints.setdefault(key, {"connections": 0, "total_ms": 0.0, "max_ms": 0.0, "last_at": now})
        e["connections"] += 1
        e["total_ms"] += hold_ms
        e["max_ms"] = max(e["max_ms"], hold_ms)
        e["last_at"] = now


def usage_snapshot() -> tuple[list[dict], list[dict]]:
    with _lock:
        history = [{"at": at, **vals} for at, vals in sorted(_minutes.items())]
        endpoints = [
            {
                "path": path,
                "purpose": PURPOSES.get(path, "Other request"),
                "connections": e["connections"],
                "avg_hold_ms": round(e["total_ms"] / e["connections"], 1),
                "max_hold_ms": round(e["max_ms"], 1),
                "last_at": e["last_at"],
            }
            for path, e in _endpoints.items()
        ]
    endpoints.sort(key=lambda e: e["connections"], reverse=True)
    return history, endpoints


def count_request(path: str, status: int) -> None:
    if not path.startswith("/api/") or path in UNTRACKED_PATHS:
        return
    with _lock:
        _counters["requests"] += 1
        if status >= 500:
            _counters["failed_requests"] += 1


def bump(name: str) -> None:
    with _lock:
        _counters[name] += 1


def snapshot() -> tuple[list[dict], dict[str, int]]:
    with _lock:
        return list(_events), dict(_counters)


def has_recent_events(events: list[dict], now: datetime) -> bool:
    return any(now - e["at"] <= RECENT for e in events)


def reset() -> None:
    with _lock:
        _events.clear()
        _counters.clear()
        _minutes.clear()
        _endpoints.clear()
