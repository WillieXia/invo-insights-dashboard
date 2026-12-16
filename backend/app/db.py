import os
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            os.environ["DATABASE_URL"],
            min_size=1,
            max_size=5,
            kwargs={"row_factory": dict_row, "options": "-c timezone=UTC -c default_transaction_read_only=on"},
            open=True,
        )
    return _pool


@contextmanager
def cursor():
    with get_pool().connection() as conn:
        with conn.cursor() as cur:
            yield cur
