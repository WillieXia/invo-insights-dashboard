import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import psycopg

from .db import cursor, describe

SHUTDOWN_WAIT_SECONDS = 15

log = logging.getLogger(__name__)

GRAIN_HASH = (
    "hashtextextended(concat_ws('|', COALESCE(campaign_id, '~'), location_id, COALESCE(outcome, '~'), "
    "answered, COALESCE(agent_id, '~')), 0)::numeric"
)
RECONCILE_SQL = f"""
WITH c AS (
    SELECT (started_at AT TIME ZONE 'UTC')::date AS day, is_pseudo, count(*) AS calls,
           COALESCE(sum(revenue_usd), 0) AS revenue,
           sum({GRAIN_HASH}) AS grain,
           COALESCE(sum({GRAIN_HASH} * revenue_usd), 0) AS grain_revenue
    FROM calls GROUP BY 1, 2
),
d AS (
    SELECT day, is_pseudo, sum(calls) AS calls, sum(revenue) AS revenue,
           sum({GRAIN_HASH} * calls) AS grain,
           sum({GRAIN_HASH} * revenue) AS grain_revenue
    FROM calls_daily GROUP BY 1, 2
)
SELECT day, is_pseudo,
       COALESCE(c.calls, 0) AS calls, COALESCE(d.calls, 0) AS rolled,
       (c.calls, c.revenue, c.grain, c.grain_revenue)
           IS NOT DISTINCT FROM (d.calls, d.revenue, d.grain, d.grain_revenue) AS matches
FROM c FULL JOIN d USING (day, is_pseudo)
"""
META_CHECK_SQL = """
SELECT (m.first_call, m.last_call, m.first_real, m.last_real, m.real_calls, m.pseudo_calls,
        m.unattributed_real_calls, m.unattributed_pseudo_calls)
           IS NOT DISTINCT FROM (c.first_call, c.last_call, c.first_real, c.last_real, c.real_calls, c.pseudo_calls,
                                 c.unattributed_real_calls, c.unattributed_pseudo_calls) AS matches
FROM (SELECT true AS id) k
LEFT JOIN calls_meta m ON m.id
CROSS JOIN (
    SELECT min(started_at) AS first_call, max(started_at) AS last_call,
           min(started_at) FILTER (WHERE NOT is_pseudo) AS first_real,
           max(started_at) FILTER (WHERE NOT is_pseudo) AS last_real,
           count(*) FILTER (WHERE NOT is_pseudo) AS real_calls,
           count(*) FILTER (WHERE is_pseudo) AS pseudo_calls,
           count(*) FILTER (WHERE campaign_id IS NULL AND NOT is_pseudo) AS unattributed_real_calls,
           count(*) FILTER (WHERE campaign_id IS NULL AND is_pseudo) AS unattributed_pseudo_calls
    FROM calls
) c
"""


DEFAULT_INTERVAL_SECONDS = 1800.0
STATEMENT_TIMEOUT = "600s"


def interval_seconds() -> float:
    raw = os.environ.get("ROLLUP_RECONCILE_SECONDS")
    if raw is None:
        return DEFAULT_INTERVAL_SECONDS
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not math.isfinite(value) or value <= 0:
        log.warning("ignoring ROLLUP_RECONCILE_SECONDS=%r; using %s", raw, DEFAULT_INTERVAL_SECONDS)
        return DEFAULT_INTERVAL_SECONDS
    return value


@dataclass
class State:
    checked_at: datetime | None = None
    days_checked: int = 0
    duration_ms: float | None = None
    error: str | None = None
    mismatched: frozenset[tuple[date, bool]] = field(default_factory=frozenset)
    meta_matches: bool | None = None
    meta_error: str | None = None


_state = State()
_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None
_active: psycopg.Connection | None = None


def snapshot() -> State:
    with _lock:
        return State(**_state.__dict__)


def public_error(error: BaseException) -> str:
    return f"{type(error).__name__} (details in the server log)"


def run_once() -> State:
    global _active
    started = time.perf_counter()
    try:
        with cursor() as cur:
            with _lock:
                _active = cur.connection
            try:
                cur.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
                cur.execute(RECONCILE_SQL)
                rows = cur.fetchall()
                meta_matches, meta_error = _check_meta(cur)
            finally:
                with _lock:
                    _active = None
    except psycopg.Error as error:
        with _lock:
            _state.error = public_error(error)
        log.warning("rollup reconciliation failed: %s", describe(error))
        return snapshot()
    mismatched = frozenset((r["day"], r["is_pseudo"]) for r in rows if not r["matches"])
    with _lock:
        _state.checked_at = datetime.now(UTC)
        _state.days_checked = len(rows)
        _state.duration_ms = round((time.perf_counter() - started) * 1000, 1)
        _state.error = None
        _state.mismatched = mismatched
        _state.meta_matches = meta_matches
        _state.meta_error = meta_error
    if mismatched:
        log.error("calls_daily differs from calls on %d days", len(mismatched))
    if meta_matches is False:
        log.error("calls_meta is missing or differs from calls")
    return snapshot()


def _check_meta(cur) -> tuple[bool | None, str | None]:
    try:
        with cur.connection.transaction():
            cur.execute(META_CHECK_SQL)
            return bool(cur.fetchone()["matches"]), None
    except psycopg.errors.UndefinedTable:
        return False, None
    except psycopg.Error as error:
        log.warning("calls_meta check failed: %s", describe(error))
        return None, public_error(error)


def is_verified(state: State, now: datetime | None = None) -> bool:
    if state.checked_at is None:
        return False
    now = now or datetime.now(UTC)
    return now - state.checked_at <= timedelta(seconds=3 * interval_seconds())


def meta_is_trusted(now: datetime | None = None) -> bool:
    state = snapshot()
    return state.meta_matches is True and is_verified(state, now)


def range_is_clean(start: datetime, end: datetime, include_pseudo: bool) -> bool:
    state = snapshot()
    if not is_verified(state):
        return False
    first = start.astimezone(UTC).date()
    last = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
    return not any(first <= day <= last and (include_pseudo or not pseudo) for day, pseudo in state.mismatched)


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            run_once()
        except Exception as error:
            with _lock:
                _state.error = public_error(error)
            log.exception("rollup reconciliation crashed; retrying next interval")
        stop.wait(interval_seconds())


def start() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(_stop,), name="rollup-reconcile", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
    with _lock:
        active = _active
    if active is not None:
        try:
            active.cancel_safe(timeout=5)
        except psycopg.Error as error:
            log.warning("could not cancel the running reconciliation: %s", describe(error))
    if _thread is not None:
        _thread.join(timeout=SHUTDOWN_WAIT_SECONDS)
        if _thread.is_alive():
            log.warning("rollup reconciliation did not stop within %s s", SHUTDOWN_WAIT_SECONDS)
