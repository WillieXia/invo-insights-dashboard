import logging

import psycopg

from . import reconcile
from .db import describe, one

log = logging.getLogger(__name__)

STORED_SQL = (
    "SELECT version, first_call, last_call, first_real, last_real, has_pseudo, unattributed_any, unattributed_real "
    "FROM calls_meta WHERE id"
)
LIVE_SQL = (
    "SELECT NULL::bigint AS version, "
    "(SELECT min(started_at) FROM calls) AS first_call, "
    "(SELECT max(started_at) FROM calls) AS last_call, "
    "(SELECT min(started_at) FROM calls WHERE NOT is_pseudo) AS first_real, "
    "(SELECT max(started_at) FROM calls WHERE NOT is_pseudo) AS last_real, "
    "EXISTS (SELECT 1 FROM calls WHERE is_pseudo) AS has_pseudo, "
    "EXISTS (SELECT 1 FROM calls WHERE campaign_id IS NULL) AS unattributed_any, "
    "EXISTS (SELECT 1 FROM calls WHERE campaign_id IS NULL AND NOT is_pseudo) AS unattributed_real"
)


def stored(cur) -> dict | None:
    if not reconcile.meta_is_trusted():
        return None
    try:
        with cur.connection.transaction():
            cur.execute(STORED_SQL)
            return cur.fetchone()
    except psycopg.Error as error:
        log.warning("could not read calls_meta; reading calls directly: %s", describe(error))
        return None


def current(cur) -> dict:
    row = stored(cur)
    if row is not None:
        return row
    cur.execute(LIVE_SQL)
    return one(cur)
