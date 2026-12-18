from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg import sql
from psycopg.errors import UndefinedTable

from . import calls_meta, reconcile
from .db import cursor, one
from .filters import MAX_WINDOW, OUTCOMES, UNATTRIBUTED, UNATTRIBUTED_ID, Filters

STORED_OUTCOMES = tuple(o for o in OUTCOMES if o != "unknown")
DERIVED_OUTCOMES = (("unknown", sql.SQL("c.answered")), ("missed", sql.SQL("NOT c.answered")))
OUTCOME_EXPR = sql.SQL("COALESCE(c.outcome, CASE {} END)").format(
    sql.SQL(" ").join(sql.SQL("WHEN {} THEN {}").format(cond, sql.Literal(label)) for label, cond in DERIVED_OUTCOMES)
)
SOURCE_EXPR = sql.SQL("COALESCE(cm.name, {})").format(sql.Literal(UNATTRIBUTED))
SOURCE_ID_EXPR = sql.SQL("COALESCE(c.campaign_id, {})").format(sql.Literal(UNATTRIBUTED_ID))
DIMENSIONS = sql.SQL(
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id LEFT JOIN locations l ON l.location_id = c.location_id"
)
DAY_START = sql.SQL("(d.day::timestamp AT TIME ZONE 'UTC')")
ROLLUP_DAYS = sql.SQL("d.day >= %(rs)s AND d.day < %(re)s")
EDGE_CALLS = sql.SQL(
    "((r.started_at >= %(start)s AND r.started_at < %(lo_end)s) "
    "OR (r.started_at >= %(hi_start)s AND r.started_at < %(end)s))"
)
CALL_ROWS = sql.SQL(
    "SELECT r.started_at, r.campaign_id, r.location_id, r.outcome, r.answered, "
    "r.is_pseudo, r.revenue_usd, 1::bigint AS n FROM calls r"
)
BASE = sql.SQL("FROM calls c {}").format(DIMENSIONS)
CALLS_BASE = sql.SQL("FROM ({}) c {}").format(CALL_ROWS, DIMENSIONS)
ROLLUP_BASE = sql.SQL(
    "FROM (SELECT {day} AS started_at, d.campaign_id, d.location_id, d.outcome, d.answered, d.is_pseudo, "
    "d.revenue AS revenue_usd, d.calls::bigint AS n FROM calls_daily d WHERE {days} "
    "UNION ALL {calls} WHERE {edges}) c {dims}"
).format(day=DAY_START, days=ROLLUP_DAYS, calls=CALL_ROWS, edges=EDGE_CALLS, dims=DIMENSIONS)
AGENTS_CALLS = sql.SQL("FROM calls c")
AGENTS_ROLLUP = sql.SQL(
    "FROM (SELECT {day} AS started_at, d.agent_id, d.campaign_id, d.location_id, d.outcome, d.answered, "
    "d.is_pseudo FROM agents_daily d WHERE {days} "
    "UNION ALL SELECT r.started_at, r.agent_id, r.campaign_id, r.location_id, r.outcome, r.answered, r.is_pseudo "
    "FROM calls r WHERE r.agent_id IS NOT NULL AND {edges}) c"
).format(day=DAY_START, days=ROLLUP_DAYS, edges=EDGE_CALLS)
SERIES = sql.SQL(
    "SELECT generate_series(date_trunc(%(gran)s, %(start)s::timestamptz), "
    "date_trunc(%(gran)s, %(end)s::timestamptz - interval '1 second'), %(step)s::interval) AS bucket"
)


def rollup_window(f: Filters) -> dict:
    start = f.start.astimezone(UTC)
    end = f.end.astimezone(UTC)
    first = start.replace(hour=0, minute=0, second=0, microsecond=0)
    if first < start:
        first += timedelta(days=1)
    last = end.replace(hour=0, minute=0, second=0, microsecond=0)
    if first >= last:
        day = start.date()
        return {"rs": day, "re": day, "lo_end": f.end, "hi_start": f.end}
    return {"rs": first.date(), "re": last.date(), "lo_end": first, "hi_start": last}


def use_rollup(cur, f: Filters, wanted: bool) -> bool:
    return wanted and reconcile.range_is_clean(f.start, f.end, f.include_pseudo) and _check_rollup(cur)["ok"]


def _series_scope(cur, f: Filters, granularity: str) -> tuple[bool, sql.Composable, sql.Composable, dict]:
    rollup = use_rollup(cur, f, granularity == "day")
    where, base, params = _scope(f, rollup)
    params.update({"gran": granularity, "step": "1 hour" if granularity == "hour" else "1 day"})
    return rollup, where, base, params


def _scope(f: Filters, rollup: bool) -> tuple[sql.Composable, sql.Composable, dict]:
    where, params = filter_where(f)
    if not rollup:
        return where, CALLS_BASE, params
    return where, ROLLUP_BASE, {**params, **rollup_window(f)}


def filter_where(f: Filters) -> tuple[sql.Composable, dict]:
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
    if f.locations:
        clauses.append(sql.SQL("c.location_id = ANY(%(location_ids)s)"))
        params["location_ids"] = list(f.locations)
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


SPEND_BASE = sql.SQL(
    "SELECT c.location_id, c.campaign_id, COALESCE(sum(c.n), 0)::bigint AS calls, "
    "min(c.started_at)::date AS first_day, max(c.started_at)::date AS last_day "
    "{base} WHERE {where} AND c.campaign_id IS NOT NULL GROUP BY 1, 2"
)
SPANS = sql.SQL(
    "SELECT campaign_id, sum(calls) AS calls, "
    "greatest(min(first_day)::timestamptz, %(start)s::timestamptz) AS lo, "
    "least((max(last_day) + 1)::timestamptz, %(end)s::timestamptz, "
    "(SELECT max(started_at) FROM calls WHERE %(clock_all)s OR NOT is_pseudo)) AS hi "
    "FROM spend_base GROUP BY 1"
)


def _spend_ctes(f: Filters, rollup: bool) -> tuple[sql.Composable, dict]:
    where, base, params = _scope(replace(f, outcomes=(), locations=()), rollup)
    params["clock_all"] = f.include_pseudo
    picked = sql.SQL("TRUE")
    if f.locations:
        picked = sql.SQL("location_id = ANY(%(location_ids)s)")
        params["location_ids"] = list(f.locations)
    ctes = sql.SQL(
        "spend_base AS ({base}), spans AS ({spans}), "
        "picked AS (SELECT location_id, campaign_id, calls FROM spend_base WHERE {picked}), "
        "allocated AS ("
        "SELECT p.location_id, p.campaign_id, "
        "(cm.daily_budget_usd * extract(epoch FROM s.hi - s.lo) / 86400 * p.calls / s.calls)::float8 AS spend "
        "FROM picked p JOIN spans s ON s.campaign_id = p.campaign_id "
        "JOIN campaigns cm ON cm.campaign_id = p.campaign_id)"
    ).format(base=SPEND_BASE.format(base=base, where=where), spans=SPANS, picked=picked)
    return ctes, params


def _outcome_count(outcome: str) -> sql.Composable:
    return sql.SQL("COALESCE(sum(c.n) FILTER (WHERE {} = {}), 0)::bigint AS {}").format(
        OUTCOME_EXPR, sql.Literal(outcome), sql.Identifier(outcome)
    )


def _rate(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


_filter_cache: dict[bool, tuple[int, dict]] = {}


def get_filter_options(include_pseudo: bool) -> dict:
    with cursor() as cur:
        meta = calls_meta.current(cur)
        version = meta["version"]
        cached = _filter_cache.get(include_pseudo)
        if version is not None and cached is not None and cached[0] == version:
            return deepcopy(cached[1])
        unattributed = meta["unattributed_any" if include_pseudo else "unattributed_real"]
        cur.execute(
            sql.SQL(
                "SELECT campaign_id AS id, name, channel FROM campaigns WHERE %(all)s OR NOT is_pseudo "
                "UNION ALL "
                "SELECT {id}, {name}, 'unattributed' WHERE %(unattributed)s "
                "ORDER BY name"
            ).format(id=sql.Literal(UNATTRIBUTED_ID), name=sql.Literal(UNATTRIBUTED)),
            {"all": include_pseudo, "unattributed": unattributed},
        )
        sources = cur.fetchall()
        cur.execute(
            "SELECT location_id AS id, name, timezone FROM locations WHERE %(all)s OR NOT is_pseudo ORDER BY name",
            {"all": include_pseudo},
        )
        locations = cur.fetchall()
    options = {
        "sources": sources,
        "locations": locations,
        "outcomes": OUTCOMES,
        "min_date": meta["first_call" if include_pseudo else "first_real"],
        "max_date": meta["last_call" if include_pseudo else "last_real"],
        "max_window_days": MAX_WINDOW.days,
        "real_start": meta["first_real"],
        "has_pseudo": bool(meta["has_pseudo"]),
    }
    if version is not None:
        _filter_cache[include_pseudo] = (version, deepcopy(options))
    return options


ROLLUP_CHECK = """
SELECT p.is_pseudo,
       (SELECT (max(c.started_at) AT TIME ZONE 'UTC')::date FROM calls c WHERE c.is_pseudo = p.is_pseudo) AS calls_day,
       (SELECT max(d.day) FROM calls_daily d WHERE d.is_pseudo = p.is_pseudo) AS rollup_day
FROM (VALUES (false), (true)) p(is_pseudo)
ORDER BY p.is_pseudo
"""
ROLLUP_FIX = "Rebuild it as the admin with sql/02_rollup.sql (psql -1, once per pseudo value) or reload."


def _rollup_problem(r: dict) -> str | None:
    kind = "pseudo" if r["is_pseudo"] else "real"
    if r["calls_day"] == r["rollup_day"]:
        return None
    if r["rollup_day"] is None:
        return f"calls_daily has no {kind} rows but calls does."
    if r["calls_day"] is None:
        return f"calls_daily has {kind} rows but calls has none."
    return f"calls_daily {kind} rows end {r['rollup_day']} but calls ends {r['calls_day']}."


def _check_rollup(cur) -> dict:
    try:
        with cur.connection.transaction():
            cur.execute(ROLLUP_CHECK)
            rows = cur.fetchall()
    except UndefinedTable:
        return {"ok": False, "message": f"calls_daily does not exist. Apply sql/01_schema.sql. {ROLLUP_FIX}"}
    except psycopg.Error as error:
        return {"ok": False, "message": f"Could not check calls_daily: {reconcile.public_error(error)}"}
    problems = [p for p in (_rollup_problem(r) for r in rows) if p]
    if problems:
        return {
            "ok": False,
            "message": " ".join(
                [*problems, "Totals are read from calls directly until fixed (slower, still correct).", ROLLUP_FIX]
            ),
        }
    days = [r["rollup_day"] for r in rows if r["rollup_day"] is not None]
    if not days:
        return {"ok": True, "message": "No calls loaded."}
    return {"ok": True, "message": f"Daily rollup is current through {max(days)}."}


def reconciliation_fields(state: reconcile.State) -> dict:
    return {
        "reconciled_at": state.checked_at,
        "days_checked": state.days_checked,
        "mismatched_days": sorted({day for day, _ in state.mismatched}),
        "reconcile_error": state.error,
    }


def _meta_problem(state: reconcile.State) -> str | None:
    if state.meta_matches is False:
        return (
            "Full check found calls_meta (stored filter values) is missing or differs from calls. "
            f"Filters are read from calls directly until fixed. {ROLLUP_FIX}"
        )
    if state.meta_error is not None:
        return (
            f"Could not check calls_meta (stored filter values): {state.meta_error}. "
            "Filters are read from calls directly until a check succeeds."
        )
    return None


def get_rollup_status() -> dict:
    status = _rollup_status()
    problem = _meta_problem(reconcile.snapshot())
    if problem is None:
        return status
    message = problem if status["ok"] else f"{status['message']} {problem}"
    return {**status, "ok": False, "message": message}


def _rollup_status() -> dict:
    try:
        with cursor() as cur:
            status = _check_rollup(cur)
    except psycopg.Error as error:
        status = {"ok": False, "message": f"Could not check calls_daily: {reconcile.public_error(error)}"}
    state = reconcile.snapshot()
    extra = reconciliation_fields(state)
    if state.mismatched:
        days = extra["mismatched_days"]
        shown = ", ".join(str(d) for d in days[:5]) + (f" and {len(days) - 5} more" if len(days) > 5 else "")
        return {
            **extra,
            "ok": False,
            "message": f"Full check found calls_daily differs from calls on {len(days)} days ({shown}). "
            f"Ranges touching them read calls directly until fixed. {ROLLUP_FIX}",
        }
    if not status["ok"]:
        return {**extra, **status}
    if state.checked_at is None and state.error is None:
        return {
            **extra,
            **status,
            "message": "First full check of calls_daily is running; totals are read from calls until it passes.",
        }
    if not reconcile.is_verified(state):
        reason = f" Last attempt failed: {state.error}" if state.error else ""
        return {
            **extra,
            "ok": False,
            "message": "No recent full check of calls_daily against calls; totals are read from calls directly "
            f"until one succeeds.{reason}",
        }
    return {**extra, **status}


def get_summary(f: Filters) -> dict:
    with cursor() as cur:
        rollup = use_rollup(cur, f, True)
        where, base, params = _scope(f, rollup)
        query = sql.SQL(
            """
            SELECT COALESCE(sum(c.n), 0)::bigint AS calls,
                   COALESCE(sum(c.n) FILTER (WHERE c.answered), 0)::bigint AS answered,
                   {booked},
                   COALESCE(sum(c.n) FILTER (WHERE {outcome} = 'qualified_lead'), 0)::bigint AS qualified_leads,
                   COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
            {base} WHERE {where}
            """
        ).format(booked=_outcome_count("booked"), outcome=OUTCOME_EXPR, base=base, where=where)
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
    with cursor() as cur:
        rollup = use_rollup(cur, f, True)
        where, base, params = _scope(f, rollup)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            source_spend AS (SELECT campaign_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            matched AS (
                SELECT {source_id} AS source_id,
                       COALESCE(max(cm.name), {unattributed}) AS source,
                       COALESCE(max(cm.channel), 'unattributed') AS channel,
                       COALESCE(sum(c.n), 0)::bigint AS total,
                       COALESCE(sum(c.n) FILTER (WHERE c.answered), 0)::bigint AS answered,
                       {counts},
                       COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue
                {base} WHERE {where}
                GROUP BY 1
            )
            SELECT COALESCE(m.source_id, ss.campaign_id) AS source_id,
                   COALESCE(m.source, cm.name) AS source,
                   COALESCE(m.channel, cm.channel) AS channel,
                   COALESCE(m.total, 0) AS total,
                   COALESCE(m.answered, 0) AS answered,
                   {zeroed},
                   COALESCE(m.revenue, 0)::float8 AS revenue,
                   COALESCE(ss.spend, 0)::float8 AS spend
            FROM matched m
            FULL JOIN source_spend ss ON ss.campaign_id = m.source_id
            LEFT JOIN campaigns cm ON cm.campaign_id = ss.campaign_id
            ORDER BY total DESC, source
            """
        ).format(
            ctes=ctes,
            source_id=SOURCE_ID_EXPR,
            unattributed=sql.Literal(UNATTRIBUTED),
            counts=sql.SQL(", ").join(_outcome_count(o) for o in OUTCOMES),
            zeroed=sql.SQL(", ").join(sql.SQL("COALESCE(m.{0}, 0) AS {0}").format(sql.Identifier(o)) for o in OUTCOMES),
            base=base,
            where=where,
        )
        params = {**spend_params, **params}
        cur.execute(query, params)
        return cur.fetchall()


def get_offices(f: Filters) -> list[dict]:
    with cursor() as cur:
        rollup = use_rollup(cur, f, True)
        where, base, params = _scope(f, rollup)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            office_spend AS (SELECT location_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            metrics AS (
                SELECT c.location_id,
                       COALESCE(sum(c.n), 0)::bigint AS calls,
                       COALESCE(sum(c.n) FILTER (WHERE c.answered), 0)::bigint AS answered,
                       {booked},
                       COALESCE(sum(c.n) FILTER (WHERE {outcome} = 'qualified_lead'), 0)::bigint AS qualified_leads,
                       COALESCE(sum(c.n) FILTER (WHERE {outcome} = 'missed'), 0)::bigint AS missed,
                       COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue,
                       COALESCE(
                           sum(c.n) FILTER (WHERE {outcome} = 'booked' AND cm.daily_budget_usd > 0), 0
                       )::bigint AS paid_booked,
                       COALESCE(sum(c.revenue_usd) FILTER (WHERE cm.daily_budget_usd > 0), 0)::float8 AS paid_revenue
                {base} WHERE {where}
                GROUP BY 1
            ),
            office_agents AS (
                SELECT c.location_id, count(DISTINCT c.agent_id) AS agents
                {agents_base} WHERE {where} AND c.agent_id IS NOT NULL
                GROUP BY 1
            )
            SELECT l.location_id, l.name, l.timezone,
                   COALESCE(m.calls, 0) AS calls,
                   COALESCE(m.answered, 0) AS answered,
                   COALESCE(m.booked, 0) AS booked,
                   COALESCE(m.qualified_leads, 0) AS qualified_leads,
                   COALESCE(m.missed, 0) AS missed,
                   COALESCE(m.revenue, 0)::float8 AS revenue,
                   COALESCE(m.paid_booked, 0) AS paid_booked,
                   COALESCE(m.paid_revenue, 0)::float8 AS paid_revenue,
                   COALESCE(os.spend, 0)::float8 AS spend,
                   COALESCE(oa.agents, 0) AS agents
            FROM locations l
            LEFT JOIN metrics m ON m.location_id = l.location_id
            LEFT JOIN office_agents oa ON oa.location_id = l.location_id
            LEFT JOIN office_spend os ON os.location_id = l.location_id
            WHERE m.location_id IS NOT NULL OR os.location_id IS NOT NULL
            ORDER BY revenue DESC, l.name
            """
        ).format(
            ctes=ctes,
            booked=_outcome_count("booked"),
            outcome=OUTCOME_EXPR,
            base=base,
            agents_base=AGENTS_ROLLUP if rollup else AGENTS_CALLS,
            where=where,
        )
        cur.execute(query, {**spend_params, **params})
        return cur.fetchall()


def get_volume(f: Filters, granularity: str) -> list[dict]:
    with cursor() as cur:
        _, where, base, params = _series_scope(cur, f, granularity)
        query = sql.SQL(
            """
            WITH f AS (
                SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                       c.answered AS answered,
                       {outcome} AS outcome,
                       c.n
                {base} WHERE {where}
            ),
            b AS (
                {series}
            )
            SELECT b.bucket,
                   COALESCE(sum(f.n), 0)::bigint AS calls,
                   COALESCE(sum(f.n) FILTER (WHERE f.answered), 0)::bigint AS answered,
                   {counts}
            FROM b LEFT JOIN f ON f.bucket = b.bucket
            GROUP BY b.bucket
            ORDER BY b.bucket
            """
        ).format(
            series=SERIES,
            outcome=OUTCOME_EXPR,
            base=base,
            where=where,
            counts=sql.SQL(", ").join(
                sql.SQL("COALESCE(sum(f.n) FILTER (WHERE f.outcome = {}), 0)::bigint AS {}").format(
                    sql.Literal(o), sql.Identifier(o)
                )
                for o in OUTCOMES
            ),
        )
        cur.execute(query, params)
        return cur.fetchall()


def get_history(f: Filters, granularity: str) -> list[dict]:
    with cursor() as cur:
        rollup, where, base, params = _series_scope(cur, f, granularity)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            campaign_spend AS (SELECT campaign_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            rates AS (
                SELECT s.lo, s.hi, cs.spend / NULLIF(extract(epoch FROM s.hi - s.lo), 0) AS per_second
                FROM campaign_spend cs
                JOIN spans s ON s.campaign_id = cs.campaign_id
            ),
            f AS (
                SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                       c.answered,
                       {outcome} AS outcome,
                       c.n,
                       c.revenue_usd,
                       COALESCE(cm.daily_budget_usd > 0, false) AS paid
                {base} WHERE {where}
            ),
            series AS (
                {series}
            ),
            bucket_spend AS (
                SELECT b.bucket,
                       sum(r.per_second * extract(epoch FROM
                           least(b.bucket + %(step)s::interval, r.hi) - greatest(b.bucket, r.lo))) AS spend
                FROM series b
                JOIN rates r ON r.lo < b.bucket + %(step)s::interval AND r.hi > b.bucket
                GROUP BY 1
            )
            SELECT b.bucket,
                   COALESCE(sum(f.n), 0)::bigint AS calls,
                   COALESCE(sum(f.n) FILTER (WHERE f.answered), 0)::bigint AS answered,
                   COALESCE(sum(f.n) FILTER (WHERE f.outcome = 'booked'), 0)::bigint AS booked,
                   COALESCE(sum(f.n) FILTER (WHERE f.outcome = 'qualified_lead'), 0)::bigint AS qualified_leads,
                   COALESCE(sum(f.revenue_usd), 0)::float8 AS revenue,
                   COALESCE(sum(f.n) FILTER (WHERE f.paid), 0)::bigint AS paid_calls,
                   COALESCE(sum(f.n) FILTER (WHERE f.paid AND f.outcome = 'booked'), 0)::bigint AS paid_booked,
                   COALESCE(sum(f.revenue_usd) FILTER (WHERE f.paid), 0)::float8 AS paid_revenue,
                   COALESCE(max(bs.spend), 0)::float8 AS spend
            FROM series b
            LEFT JOIN f ON f.bucket = b.bucket
            LEFT JOIN bucket_spend bs ON bs.bucket = b.bucket
            GROUP BY b.bucket
            ORDER BY b.bucket
            """
        ).format(ctes=ctes, series=SERIES, outcome=OUTCOME_EXPR, base=base, where=where)
        cur.execute(query, {**spend_params, **params})
        return cur.fetchall()


def get_source_history(f: Filters, granularity: str) -> list[dict]:
    with cursor() as cur:
        _, where, base, params = _series_scope(cur, f, granularity)
        query = sql.SQL(
            """
            WITH f AS (
                SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                       {source_id} AS source_id,
                       {source} AS source,
                       c.answered,
                       {outcome} AS outcome,
                       c.n
                {base} WHERE {where}
            ),
            b AS (
                {series}
            ),
            s AS (SELECT DISTINCT source_id, source FROM f),
            agg AS (
                SELECT bucket, source_id,
                       COALESCE(sum(n), 0)::bigint AS calls,
                       COALESCE(sum(n) FILTER (WHERE answered), 0)::bigint AS answered,
                       COALESCE(sum(n) FILTER (WHERE outcome = 'booked'), 0)::bigint AS booked,
                       COALESCE(sum(n) FILTER (WHERE outcome = 'qualified_lead'), 0)::bigint AS qualified_leads
                FROM f GROUP BY 1, 2
            )
            SELECT b.bucket, s.source_id, s.source,
                   COALESCE(agg.calls, 0) AS calls,
                   COALESCE(agg.answered, 0) AS answered,
                   COALESCE(agg.booked, 0) AS booked,
                   COALESCE(agg.qualified_leads, 0) AS qualified_leads
            FROM b CROSS JOIN s
            LEFT JOIN agg ON agg.bucket = b.bucket AND agg.source_id = s.source_id
            ORDER BY b.bucket, s.source
            """
        ).format(
            series=SERIES, source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, outcome=OUTCOME_EXPR, base=base, where=where
        )
        cur.execute(query, params)
        return cur.fetchall()


def get_recent_calls(f: Filters, limit: int, before: datetime | None, before_id: str | None = None) -> list[dict]:
    where, params = filter_where(f)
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


def get_data_quality() -> dict:
    by_source = sql.SQL(
        "SELECT {source_id} AS source_id, {source} AS source, count(*) AS calls, "
        "count(*) FILTER (WHERE c.dq_flag IS NOT NULL) AS flagged "
        "{base} WHERE NOT c.is_pseudo GROUP BY 1, 2 ORDER BY 4 DESC, 3 DESC"
    ).format(source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, base=BASE)
    sections: dict[str, sql.SQL | sql.Composed] = {
        "checks": sql.SQL(
            "SELECT check_name, label, severity, rows, total, detail, loaded_at FROM load_audit ORDER BY position"
        ),
        "by_source": by_source,
        "flags": sql.SQL(
            "SELECT dq_flag AS flag, count(*) AS rows FROM calls WHERE NOT is_pseudo AND dq_flag IS NOT NULL "
            "GROUP BY 1 ORDER BY 2 DESC"
        ),
    }
    result = {}
    with cursor() as cur:
        for key, query in sections.items():
            cur.execute(query)
            result[key] = cur.fetchall()
    return result
