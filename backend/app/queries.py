from datetime import datetime

from .db import cursor
from .filters import MAX_WINDOW, OUTCOMES, UNATTRIBUTED, Filters

OUTCOME_EXPR = "COALESCE(c.outcome, CASE WHEN c.answered THEN 'unknown' ELSE 'missed' END)"
SOURCE_EXPR = f"COALESCE(cm.name, '{UNATTRIBUTED}')"
BASE = (
    "FROM calls c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)


def _where(f: Filters) -> tuple[str, dict]:
    clauses = ["c.started_at >= %(start)s", "c.started_at < %(end)s"]
    params: dict = {"start": f.start, "end": f.end}
    if f.sources:
        clauses.append(f"{SOURCE_EXPR} = ANY(%(sources)s)")
        params["sources"] = list(f.sources)
    if f.outcomes:
        clauses.append(f"{OUTCOME_EXPR} = ANY(%(outcomes)s)")
        params["outcomes"] = list(f.outcomes)
    return " AND ".join(clauses), params


def _rate(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def get_filter_options() -> dict:
    with cursor() as cur:
        cur.execute(f"SELECT DISTINCT {SOURCE_EXPR} AS source {BASE} ORDER BY 1")
        sources = [r["source"] for r in cur.fetchall()]
        cur.execute("SELECT min(started_at) AS min_date, max(started_at) AS max_date FROM calls")
        bounds = cur.fetchone()
    return {
        "sources": sources,
        "outcomes": OUTCOMES,
        "min_date": bounds["min_date"],
        "max_date": bounds["max_date"],
        "max_window_days": MAX_WINDOW.days,
    }


def get_summary(f: Filters) -> dict:
    where, params = _where(f)
    sql = f"""
        SELECT count(*) AS calls,
               count(*) FILTER (WHERE c.answered) AS answered,
               count(*) FILTER (WHERE {OUTCOME_EXPR} = 'booked') AS booked,
               count(*) FILTER (WHERE {OUTCOME_EXPR} = 'qualified_lead') AS qualified_leads,
               COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
        {BASE} WHERE {where}
    """
    with cursor() as cur:
        cur.execute(sql, params)
        r = cur.fetchone()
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
    counts = ", ".join(
        f"count(*) FILTER (WHERE {OUTCOME_EXPR} = '{o}') AS {o}" for o in OUTCOMES
    )
    sql = f"""
        SELECT {SOURCE_EXPR} AS source,
               COALESCE(max(cm.channel), 'unattributed') AS channel,
               count(*) AS total,
               count(*) FILTER (WHERE c.answered) AS answered,
               {counts},
               COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
        {BASE} WHERE {where}
        GROUP BY 1
        ORDER BY total DESC, source
    """
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def get_volume(f: Filters, granularity: str) -> list[dict]:
    where, params = _where(f)
    step = "1 hour" if granularity == "hour" else "1 day"
    params.update({"gran": granularity, "step": step})
    sql = f"""
        WITH f AS (
            SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                   c.answered AS answered,
                   {OUTCOME_EXPR} AS outcome
            {BASE} WHERE {where}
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
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def get_recent_calls(
    f: Filters, limit: int, before: datetime | None, before_id: str | None = None
) -> list[dict]:
    where, params = _where(f)
    if before is not None and before_id is not None:
        where += " AND (c.started_at, c.call_id) < (%(before)s, %(before_id)s)"
        params.update({"before": before, "before_id": before_id})
    elif before is not None:
        where += " AND c.started_at < %(before)s"
        params["before"] = before
    params["limit"] = limit
    sql = f"""
        SELECT c.call_id,
               c.started_at,
               c.duration_seconds,
               {SOURCE_EXPR} AS source,
               c.marketing_channel AS channel,
               l.name AS office,
               {OUTCOME_EXPR} AS outcome,
               c.answered,
               c.revenue_usd::float8 AS revenue,
               c.agent_id
        {BASE} WHERE {where}
        ORDER BY c.started_at DESC, c.call_id DESC
        LIMIT %(limit)s
    """
    with cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()
