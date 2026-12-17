import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import psycopg

from .db import cursor, describe

log = logging.getLogger(__name__)

RECONCILE_SQL = """
WITH c AS (
    SELECT (started_at AT TIME ZONE 'UTC')::date AS day, is_pseudo, count(*) AS calls,
           COALESCE(sum(revenue_usd), 0) AS revenue
    FROM calls GROUP BY 1, 2
),
d AS (
    SELECT day, is_pseudo, sum(calls) AS calls, sum(revenue) AS revenue FROM calls_daily GROUP BY 1, 2
)
SELECT day, is_pseudo,
       COALESCE(c.calls, 0) AS calls, COALESCE(d.calls, 0) AS rolled,
       c.calls IS NOT DISTINCT FROM d.calls AND c.revenue IS NOT DISTINCT FROM d.revenue AS matches
FROM c FULL JOIN d USING (day, is_pseudo)
"""


def interval_seconds() -> float:
    return float(os.environ.get("ROLLUP_RECONCILE_SECONDS", 600))


@dataclass
class State:
    checked_at: datetime | None = None
    days_checked: int = 0
    duration_ms: float | None = None
    error: str | None = None
    mismatched: frozenset[tuple[date, bool]] = field(default_factory=frozenset)


_state = State()
_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def snapshot() -> State:
    with _lock:
        return State(**_state.__dict__)


def run_once() -> State:
    started = time.perf_counter()
    try:
        with cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'")
            cur.execute(RECONCILE_SQL)
            rows = cur.fetchall()
    except psycopg.Error as error:
        message = describe(error)
        with _lock:
            _state.error = message
        log.warning("rollup reconciliation failed: %s", message)
        return snapshot()
    mismatched = frozenset((r["day"], r["is_pseudo"]) for r in rows if not r["matches"])
    with _lock:
        _state.checked_at = datetime.now(UTC)
        _state.days_checked = len(rows)
        _state.duration_ms = round((time.perf_counter() - started) * 1000, 1)
        _state.error = None
        _state.mismatched = mismatched
    if mismatched:
        log.error("calls_daily differs from calls on %d days", len(mismatched))
    return snapshot()


def is_verified(state: State, now: datetime | None = None) -> bool:
    if state.checked_at is None:
        return False
    now = now or datetime.now(UTC)
    return now - state.checked_at <= timedelta(seconds=3 * interval_seconds())


def range_is_clean(start: datetime, end: datetime, include_pseudo: bool) -> bool:
    state = snapshot()
    if not is_verified(state):
        return False
    first = start.astimezone(UTC).date()
    last = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
    return not any(first <= day <= last and (include_pseudo or not pseudo) for day, pseudo in state.mismatched)


def _loop() -> None:
    while not _stop.is_set():
        run_once()
        _stop.wait(interval_seconds())


def start() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="rollup-reconcile", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=10)
