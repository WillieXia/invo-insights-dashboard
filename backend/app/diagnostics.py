import logging
import threading
from collections import Counter, deque
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from itertools import count

MAX_EVENTS = 200
RECENT = timedelta(minutes=15)
UNTRACKED_PATHS = {"/api/health", "/api/diagnostics"}

log = logging.getLogger("invo.api")
current_path: ContextVar[str | None] = ContextVar("current_path", default=None)

_lock = threading.Lock()
_events: deque[dict] = deque(maxlen=MAX_EVENTS)
_counters: Counter[str] = Counter()
_ids = count(1)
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
