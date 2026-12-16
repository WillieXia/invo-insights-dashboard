from psycopg import sql

from .db import cursor, one
from .filters import MAX_WINDOW, OUTCOMES, UNATTRIBUTED, Filters

OUTCOME_EXPR = sql.SQL("COALESCE(c.outcome, CASE WHEN c.answered THEN 'unknown' ELSE 'missed' END)")
SOURCE_EXPR = sql.SQL("COALESCE(cm.name, {})").format(sql.Literal(UNATTRIBUTED))
BASE = sql.SQL(
    "FROM calls c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)


def _where(f: Filters) -> tuple[sql.Composable, dict]:
    clauses: list[sql.Composable] = [sql.SQL("c.started_at >= %(start)s"), sql.SQL("c.started_at < %(end)s")]
    params: dict = {"start": f.start, "end": f.end}
    if f.sources:
        clauses.append(sql.SQL("{} = ANY(%(sources)s)").format(SOURCE_EXPR))
        params["sources"] = list(f.sources)
    if f.outcomes:
        clauses.append(sql.SQL("{} = ANY(%(outcomes)s)").format(OUTCOME_EXPR))
        params["outcomes"] = list(f.outcomes)
    return sql.SQL(" AND ").join(clauses), params


def _outcome_count(outcome: str) -> sql.Composable:
    return sql.SQL("count(*) FILTER (WHERE {} = {}) AS {}").format(
        OUTCOME_EXPR, sql.Literal(outcome), sql.Identifier(outcome)
    )


def _rate(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def get_filter_options() -> dict:
    with cursor() as cur:
        cur.execute(sql.SQL("SELECT DISTINCT {} AS source {} ORDER BY 1").format(SOURCE_EXPR, BASE))
        sources = [r["source"] for r in cur.fetchall()]
        cur.execute("SELECT min(started_at) AS min_date, max(started_at) AS max_date FROM calls")
        bounds = one(cur)
    return {
        "sources": sources,
        "outcomes": OUTCOMES,
        "min_date": bounds["min_date"],
        "max_date": bounds["max_date"],
        "max_window_days": MAX_WINDOW.days,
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
        SELECT {source} AS source,
               COALESCE(max(cm.channel), 'unattributed') AS channel,
               count(*) AS total,
               {counts},
               COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
        {base} WHERE {where}
        GROUP BY 1
        ORDER BY total DESC, source
        """
    ).format(
        source=SOURCE_EXPR,
        counts=sql.SQL(", ").join(_outcome_count(o) for o in OUTCOMES),
        base=BASE,
        where=where,
    )
    with cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()
