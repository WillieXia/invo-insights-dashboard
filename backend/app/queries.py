from datetime import datetime

from psycopg import sql

from .db import cursor, one
from .filters import MAX_WINDOW, OUTCOMES, UNATTRIBUTED, UNATTRIBUTED_ID, Filters

STORED_OUTCOMES = tuple(o for o in OUTCOMES if o != "unknown")
DERIVED_OUTCOMES = (("unknown", sql.SQL("c.answered")), ("missed", sql.SQL("NOT c.answered")))
OUTCOME_EXPR = sql.SQL("COALESCE(c.outcome, CASE {} END)").format(
    sql.SQL(" ").join(sql.SQL("WHEN {} THEN {}").format(cond, sql.Literal(label)) for label, cond in DERIVED_OUTCOMES)
)
SOURCE_EXPR = sql.SQL("COALESCE(cm.name, {})").format(sql.Literal(UNATTRIBUTED))
SOURCE_ID_EXPR = sql.SQL("COALESCE(c.campaign_id, {})").format(sql.Literal(UNATTRIBUTED_ID))
BASE = sql.SQL(
    "FROM calls c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)


def _where(f: Filters) -> tuple[sql.Composable, dict]:
    clauses: list[sql.Composable] = [sql.SQL("c.started_at >= %(start)s"), sql.SQL("c.started_at < %(end)s")]
    params: dict = {"start": f.start, "end": f.end}
    if not f.include_pseudo:
        clauses.append(sql.SQL("NOT c.is_pseudo"))
    if f.sources:
        ids = [s for s in f.sources if s != UNATTRIBUTED_ID]
        sources: list[sql.Composable] = []
        if ids:
            sources.append(sql.SQL("c.campaign_id = ANY(%(source_ids)s)"))
            params["source_ids"] = ids
        if UNATTRIBUTED_ID in f.sources:
            sources.append(sql.SQL("c.campaign_id IS NULL"))
        clauses.append(sql.SQL("({})").format(sql.SQL(" OR ").join(sources)))
    if f.outcomes:
        stored = [o for o in f.outcomes if o in STORED_OUTCOMES]
        matches: list[sql.Composable] = []
        if stored:
            matches.append(sql.SQL("c.outcome = ANY(%(outcomes)s)"))
            params["outcomes"] = stored
        for label, cond in DERIVED_OUTCOMES:
            if label in f.outcomes:
                matches.append(sql.SQL("(c.outcome IS NULL AND {})").format(cond))
        clauses.append(sql.SQL("({})").format(sql.SQL(" OR ").join(matches)))
    return sql.SQL(" AND ").join(clauses), params


def _outcome_count(outcome: str) -> sql.Composable:
    return sql.SQL("count(*) FILTER (WHERE {} = {}) AS {}").format(
        OUTCOME_EXPR, sql.Literal(outcome), sql.Identifier(outcome)
    )


def _rate(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def get_filter_options(include_pseudo: bool) -> dict:
    params = {"all": include_pseudo}
    with cursor() as cur:
        cur.execute(
            sql.SQL(
                "SELECT campaign_id AS id, name, channel FROM campaigns WHERE %(all)s OR NOT is_pseudo "
                "UNION ALL "
                "SELECT {id}, {name}, 'unattributed' WHERE EXISTS ("
                "SELECT 1 FROM calls WHERE campaign_id IS NULL AND (%(all)s OR NOT is_pseudo)) "
                "ORDER BY name"
            ).format(id=sql.Literal(UNATTRIBUTED_ID), name=sql.Literal(UNATTRIBUTED)),
            params,
        )
        sources = cur.fetchall()
        cur.execute(
            "SELECT min(started_at) AS min_date, max(started_at) AS max_date FROM calls WHERE %(all)s OR NOT is_pseudo",
            params,
        )
        bounds = one(cur)
        cur.execute(
            "SELECT min(started_at) FILTER (WHERE NOT is_pseudo) AS real_start, "
            "bool_or(is_pseudo) AS has_pseudo FROM calls"
        )
        pseudo = one(cur)
    return {
        "sources": sources,
        "outcomes": OUTCOMES,
        "min_date": bounds["min_date"],
        "max_date": bounds["max_date"],
        "max_window_days": MAX_WINDOW.days,
        "real_start": pseudo["real_start"],
        "has_pseudo": bool(pseudo["has_pseudo"]),
    }


def get_summary(f: Filters) -> dict:
    where, params = _where(f)
    query = sql.SQL(
        """
        SELECT count(*) AS calls,
               count(*) FILTER (WHERE c.answered) AS answered,
               {booked},
               count(*) FILTER (WHERE {outcome} = 'qualified_lead') AS qualified_leads,
               COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
        {base} WHERE {where}
        """
    ).format(booked=_outcome_count("booked"), outcome=OUTCOME_EXPR, base=BASE, where=where)
    with cursor() as cur:
        cur.execute(query, params)
        r = one(cur)
    return {
        "calls": r["calls"],
        "answered": r["answered"],
        "answer_rate": _rate(r["answered"], r["calls"]),
        "booked": r["booked"],
        "qualified_leads": r["qualified_leads"],
        "booking_rate": _rate(r["booked"], r["answered"]),
        "revenue": r["revenue"],
        "revenue_per_call": round(r["revenue"] / r["calls"], 2) if r["calls"] else 0,
        "start": f.start,
        "end": f.end,
    }


def get_outcomes_by_source(f: Filters) -> list[dict]:
    where, params = _where(f)
    query = sql.SQL(
        """
        SELECT {source_id} AS source_id,
               COALESCE(max(cm.name), {unattributed}) AS source,
               COALESCE(max(cm.channel), 'unattributed') AS channel,
               count(*) AS total,
               count(*) FILTER (WHERE c.answered) AS answered,
               {counts},
               COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
        {base} WHERE {where}
        GROUP BY 1
        ORDER BY total DESC, source
        """
    ).format(
        source_id=SOURCE_ID_EXPR,
        unattributed=sql.Literal(UNATTRIBUTED),
        counts=sql.SQL(", ").join(_outcome_count(o) for o in OUTCOMES),
        base=BASE,
        where=where,
    )
    with cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def get_volume(f: Filters, granularity: str) -> list[dict]:
    where, params = _where(f)
    step = "1 hour" if granularity == "hour" else "1 day"
    params.update({"gran": granularity, "step": step})
    query = sql.SQL(
        """
        WITH f AS (
            SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                   c.answered AS answered,
                   {outcome} AS outcome
            {base} WHERE {where}
        ),
        b AS (
            SELECT generate_series(
                date_trunc(%(gran)s, %(start)s::timestamptz),
                date_trunc(%(gran)s, %(end)s::timestamptz - interval '1 second'),
                %(step)s::interval
            ) AS bucket
        )
        SELECT b.bucket,
               count(f.bucket) AS calls,
               count(*) FILTER (WHERE f.answered) AS answered,
               count(*) FILTER (WHERE f.outcome = 'booked') AS booked
        FROM b LEFT JOIN f ON f.bucket = b.bucket
        GROUP BY b.bucket
        ORDER BY b.bucket
        """
    ).format(outcome=OUTCOME_EXPR, base=BASE, where=where)
    with cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def get_recent_calls(f: Filters, limit: int, before: datetime | None, before_id: str | None = None) -> list[dict]:
    where, params = _where(f)
    if before is not None and before_id is not None:
        where = sql.SQL("{} AND (c.started_at, c.call_id) < (%(before)s, %(before_id)s)").format(where)
        params.update({"before": before, "before_id": before_id})
    elif before is not None:
        where = sql.SQL("{} AND c.started_at < %(before)s").format(where)
        params["before"] = before
    params["limit"] = limit
    query = sql.SQL(
        """
        SELECT c.call_id,
               c.started_at,
               c.duration_seconds,
               {source_id} AS source_id,
               {source} AS source,
               c.marketing_channel AS channel,
               l.name AS office,
               {outcome} AS outcome,
               c.answered,
               c.revenue_usd::float8 AS revenue,
               c.agent_id,
               c.is_pseudo
        {base} WHERE {where}
        ORDER BY c.started_at DESC, c.call_id DESC
        LIMIT %(limit)s
        """
    ).format(source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, outcome=OUTCOME_EXPR, base=BASE, where=where)
    with cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()
