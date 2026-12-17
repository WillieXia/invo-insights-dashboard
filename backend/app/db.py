import os
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import Connection, Cursor, OperationalError
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from . import diagnostics

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_pool: ConnectionPool[Connection[DictRow]] | None = None
SESSION_OPTIONS = "-c timezone=UTC -c default_transaction_read_only=on"
RETRY_DELAY_SECONDS = 0.5
PROBE_TIMEOUT_SECONDS = 2


@dataclass(frozen=True)
class Probe:
    ok: bool
    latency_ms: float | None
    error: str | None


def pool_settings() -> dict:
    return {
        "min_size": int(os.environ.get("DB_POOL_MIN", 1)),
        "max_size": int(os.environ.get("DB_POOL_MAX", 10)),
        "timeout": float(os.environ.get("DB_POOL_TIMEOUT", 5)),
    }


def check_connection(conn: Connection[DictRow]) -> None:
    autocommit = conn.autocommit
    conn.autocommit = True
    try:
        conn.execute("")
    finally:
        conn.autocommit = autocommit


def open_pool() -> ConnectionPool[Connection[DictRow]]:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            os.environ["DATABASE_URL"],
            connection_class=Connection[DictRow],
            **pool_settings(),
            kwargs={"row_factory": dict_row, "options": SESSION_OPTIONS},
            check=check_connection,
            open=True,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool[Connection[DictRow]]:
    return _pool or open_pool()


def describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {str(error).strip() or 'no detail'}"


def _connect(stack: ExitStack) -> Connection[DictRow]:
    try:
        return stack.enter_context(get_pool().connection())
    except (PoolTimeout, OperationalError) as first:
        diagnostics.bump("retries")
        time.sleep(RETRY_DELAY_SECONDS)
        try:
            conn = stack.enter_context(get_pool().connection())
        except (PoolTimeout, OperationalError):
            diagnostics.record("retry", "warning", f"connection failed and the retry also failed ({describe(first)})")
            raise
        diagnostics.bump("retries_recovered")
        diagnostics.record("retry", "warning", f"connection failed, succeeded on retry ({describe(first)})")
        return conn


@contextmanager
def cursor() -> Iterator[Cursor[DictRow]]:
    with ExitStack() as stack:
        conn = _connect(stack)
        started = time.perf_counter()
        state = pool_state()
        try:
            yield stack.enter_context(conn.cursor())
        finally:
            diagnostics.record_usage(
                diagnostics.current_path.get(),
                (time.perf_counter() - started) * 1000,
                max(state["size"] - state["available"], 1),
                state["waiting"],
            )


def probe() -> Probe:
    started = time.perf_counter()
    try:
        with psycopg.connect(
            os.environ["DATABASE_URL"], connect_timeout=PROBE_TIMEOUT_SECONDS, options=SESSION_OPTIONS
        ) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as error:
        return Probe(ok=False, latency_ms=None, error=describe(error))
    return Probe(ok=True, latency_ms=round((time.perf_counter() - started) * 1000, 1), error=None)


def pool_state() -> dict:
    settings = pool_settings()
    stats = _pool.get_stats() if _pool is not None else {}
    return {
        "max_size": settings["max_size"],
        "size": stats.get("pool_size", 0),
        "available": stats.get("pool_available", 0),
        "waiting": stats.get("requests_waiting", 0),
        "timeout_seconds": settings["timeout"],
    }


def one(cur: Cursor[DictRow]) -> DictRow:
    row = cur.fetchone()
    if row is None:
        raise LookupError("query returned no rows")
    return row
