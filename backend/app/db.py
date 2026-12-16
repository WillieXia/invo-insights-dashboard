import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv
from psycopg import Connection, Cursor
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_pool: ConnectionPool[Connection[DictRow]] | None = None


def pool_settings() -> dict:
    return {
        "min_size": int(os.environ.get("DB_POOL_MIN", 1)),
        "max_size": int(os.environ.get("DB_POOL_MAX", 10)),
        "timeout": float(os.environ.get("DB_POOL_TIMEOUT", 5)),
    }


def open_pool() -> ConnectionPool[Connection[DictRow]]:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            os.environ["DATABASE_URL"],
            connection_class=Connection[DictRow],
            **pool_settings(),
            kwargs={"row_factory": dict_row, "options": "-c timezone=UTC -c default_transaction_read_only=on"},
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


@contextmanager
def cursor() -> Iterator[Cursor[DictRow]]:
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            yield cur


def one(cur: Cursor[DictRow]) -> DictRow:
    row = cur.fetchone()
    if row is None:
        raise LookupError("query returned no rows")
    return row
