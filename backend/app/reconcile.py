import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import psycopg

from . import buckets
from .db import cursor, describe

SHUTDOWN_WAIT_SECONDS = 15

log = logging.getLogger(__name__)

GRAIN = "COALESCE(campaign_id, '~'), location_id, COALESCE(outcome, '~'), answered"
GRAIN_HASH = f"hashtextextended(concat_ws('|', {GRAIN}), 0)::numeric"
AGENT_HASH = f"hashtextextended(concat_ws('|', {GRAIN}, agent_id), 0)::numeric"


def _weight(kind: int, index: int) -> int:
    return (kind * 7919 + index + 1) * 2654435761 % 1000003 + 1


def _weights(kind: int, columns: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(str(_weight(kind, i)) for i in range(len(columns))) + "]"


def _weighted(kind: int, columns: tuple[str, ...]) -> str:
    return "(" + " + ".join(f"{name} * {_weight(kind, i)}" for i, name in enumerate(columns)) + ")"


HOUR = buckets.hour_sql("started_at")
DURATION = buckets.duration_bucket_sql("duration_seconds")
VALUE = f"CASE WHEN outcome = 'booked' AND revenue_usd IS NOT NULL THEN {buckets.value_bucket_sql('revenue_usd')} END"
CALL_BUCKETS = (
    f"({_weights(0, buckets.HOUR_COLUMNS)})[{HOUR} + 1] + ({_weights(1, buckets.DURATION_COLUMNS)})[{DURATION} + 1]"
    f" + COALESCE(({_weights(2, buckets.VALUE_COLUMNS)})[{VALUE} + 1], 0)"
)
ROW_BUCKETS = (
    f"{_weighted(0, buckets.HOUR_COLUMNS)} + {_weighted(1, buckets.DURATION_COLUMNS)}"
    f" + {_weighted(2, buckets.VALUE_COLUMNS)}"
)
CALL_AGENT_BUCKETS = f"({_weights(1, buckets.DURATION_COLUMNS)})[{DURATION} + 1]"
ROW_AGENT_BUCKETS = _weighted(1, buckets.DURATION_COLUMNS)
LIVE_META = """
    SELECT min(first_at) AS first_call, max(last_at) AS last_call,
           min(first_at) FILTER (WHERE NOT is_pseudo) AS first_real,
           max(last_at) FILTER (WHERE NOT is_pseudo) AS last_real,
           COALESCE(sum(calls) FILTER (WHERE NOT is_pseudo), 0)::bigint AS real_calls,
           COALESCE(sum(calls) FILTER (WHERE is_pseudo), 0)::bigint AS pseudo_calls,
           COALESCE(sum(unattributed) FILTER (WHERE NOT is_pseudo), 0)::bigint AS unattributed_real_calls,
           COALESCE(sum(unattributed) FILTER (WHERE is_pseudo), 0)::bigint AS unattributed_pseudo_calls
    FROM c
"""
META_MATCHES = """
    SELECT (m.first_call, m.last_call, m.first_real, m.last_real, m.real_calls, m.pseudo_calls,
            m.unattributed_real_calls, m.unattributed_pseudo_calls)
               IS NOT DISTINCT FROM (l.first_call, l.last_call, l.first_real, l.last_real, l.real_calls,
                                     l.pseudo_calls, l.unattributed_real_calls, l.unattributed_pseudo_calls) AS matches
    FROM (SELECT true AS id) k LEFT JOIN calls_meta m ON m.id CROSS JOIN live l
"""
CALLS_BY_DAY = f"""
c AS (
    SELECT (started_at AT TIME ZONE 'UTC')::date AS day, is_pseudo, count(*) AS calls,
           COALESCE(sum(revenue_usd), 0) AS revenue,
           sum(duration_seconds) AS seconds,
           sum({GRAIN_HASH}) AS grain,
           COALESCE(sum({GRAIN_HASH} * revenue_usd), 0) AS grain_revenue,
           sum({GRAIN_HASH} * duration_seconds) AS grain_seconds,
           sum({GRAIN_HASH} * ({CALL_BUCKETS})) AS grain_buckets,
           COALESCE(sum({AGENT_HASH}) FILTER (WHERE agent_id IS NOT NULL), 0) AS agent_grain,
           COALESCE(sum({AGENT_HASH} * revenue_usd) FILTER (WHERE agent_id IS NOT NULL), 0) AS agent_revenue,
           COALESCE(sum({AGENT_HASH} * duration_seconds) FILTER (WHERE agent_id IS NOT NULL), 0) AS agent_seconds,
           COALESCE(sum({AGENT_HASH} * ({CALL_AGENT_BUCKETS})) FILTER (WHERE agent_id IS NOT NULL), 0)
               AS agent_buckets,
           min(started_at) AS first_at, max(started_at) AS last_at,
           count(*) FILTER (WHERE campaign_id IS NULL) AS unattributed
    FROM calls GROUP BY 1, 2
),
r AS (
    SELECT day, is_pseudo, sum(calls) AS calls, sum(revenue) AS revenue, sum(duration_seconds) AS seconds,
           sum({GRAIN_HASH} * calls) AS grain,
           sum({GRAIN_HASH} * revenue) AS grain_revenue,
           sum({GRAIN_HASH} * duration_seconds) AS grain_seconds,
           sum({GRAIN_HASH} * ({ROW_BUCKETS})) AS grain_buckets
    FROM calls_daily GROUP BY 1, 2
),
a AS (
    SELECT day, is_pseudo, sum({AGENT_HASH} * calls) AS agent_grain,
           sum({AGENT_HASH} * revenue) AS agent_revenue,
           sum({AGENT_HASH} * duration_seconds) AS agent_seconds,
           sum({AGENT_HASH} * ({ROW_AGENT_BUCKETS})) AS agent_buckets
    FROM agents_daily GROUP BY 1, 2
),
d AS (
    SELECT day, is_pseudo, r.calls, r.revenue, r.seconds, r.grain, r.grain_revenue, r.grain_seconds,
           r.grain_buckets, COALESCE(a.agent_grain, 0) AS agent_grain, COALESCE(a.agent_revenue, 0) AS agent_revenue,
           COALESCE(a.agent_seconds, 0) AS agent_seconds, COALESCE(a.agent_buckets, 0) AS agent_buckets
    FROM r FULL JOIN a USING (day, is_pseudo)
)"""
DAY_ROWS = """
SELECT day, is_pseudo,
       COALESCE(c.calls, 0) AS calls, COALESCE(d.calls, 0) AS rolled,
       (c.calls, c.revenue, c.seconds, c.grain, c.grain_revenue, c.grain_seconds, c.grain_buckets, c.agent_grain,
        c.agent_revenue, c.agent_seconds, c.agent_buckets)
           IS NOT DISTINCT FROM (d.calls, d.revenue, d.seconds, d.grain, d.grain_revenue, d.grain_seconds,
                                 d.grain_buckets, d.agent_grain, d.agent_revenue, d.agent_seconds,
                                 d.agent_buckets) AS matches{meta}
FROM c FULL JOIN d USING (day, is_pseudo)
"""
RECONCILE_SQL = f"WITH {CALLS_BY_DAY}{DAY_ROWS.format(meta='')}"
RECONCILE_WITH_META_SQL = (
    f"WITH {CALLS_BY_DAY},\nlive AS ({LIVE_META}),\nmeta AS ({META_MATCHES})"
    f"{DAY_ROWS.format(meta=', (SELECT matches FROM meta) AS meta_matches')}"
)
META_PRESENT_SQL = "SELECT to_regclass('public.calls_meta') IS NOT NULL AS present"
EMPTY_META_SQL = (
    "SELECT NOT EXISTS (SELECT 1 FROM calls) AND EXISTS (SELECT 1 FROM calls_meta WHERE id AND first_call IS NULL "
    "AND real_calls = 0 AND pseudo_calls = 0 AND unattributed_real_calls = 0 AND unattributed_pseudo_calls = 0) "
    "AS matches"
)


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
                rows, meta_matches, meta_error = _reconcile(cur)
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
        log.error("calls_daily or agents_daily differs from calls on %d days", len(mismatched))
    if meta_matches is False:
        log.error("calls_meta is missing or differs from calls")
    return snapshot()


def _reconcile(cur) -> tuple[list, bool | None, str | None]:
    cur.execute(META_PRESENT_SQL)
    if not cur.fetchone()["present"]:
        cur.execute(RECONCILE_SQL)
        return cur.fetchall(), False, None
    try:
        with cur.connection.transaction():
            cur.execute(RECONCILE_WITH_META_SQL)
            rows = cur.fetchall()
            if not rows:
                cur.execute(EMPTY_META_SQL)
                return rows, bool(cur.fetchone()["matches"]), None
    except psycopg.errors.QueryCanceled:
        raise
    except psycopg.Error as error:
        log.warning("calls_meta check failed; checking calls_daily alone: %s", describe(error))
        cur.execute(RECONCILE_SQL)
        return cur.fetchall(), None, public_error(error)
    return rows, bool(rows[0]["meta_matches"]), None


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
