from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import LiteralString, cast

import psycopg
from psycopg import sql
from psycopg.errors import UndefinedTable

from . import buckets, calls_meta, reconcile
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
CALLS_BASE = sql.SQL(
    "FROM ("
    "SELECT r.started_at, r.campaign_id, r.location_id, r.outcome, r.answered, "
    "r.is_pseudo, r.revenue_usd, 1::bigint AS n FROM calls r"
    ") c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)
ROLLUP_BASE = sql.SQL(
    "FROM ("
    "SELECT (d.day::timestamp AT TIME ZONE 'UTC') AS started_at, d.campaign_id, d.location_id, d.outcome, "
    "d.answered, d.is_pseudo, d.revenue AS revenue_usd, d.calls::bigint AS n "
    "FROM calls_daily d WHERE d.day >= %(rs)s AND d.day < %(re)s "
    "UNION ALL "
    "SELECT r.started_at, r.campaign_id, r.location_id, r.outcome, r.answered, "
    "r.is_pseudo, r.revenue_usd, 1::bigint "
    "FROM calls r WHERE (r.started_at >= %(start)s AND r.started_at < %(lo_end)s) "
    "OR (r.started_at >= %(hi_start)s AND r.started_at < %(end)s)"
    ") c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)

AGENTS_CALLS = sql.SQL("FROM calls c")
AGENTS_ROLLUP = sql.SQL(
    "FROM ("
    "SELECT (d.day::timestamp AT TIME ZONE 'UTC') AS started_at, d.agent_id, d.campaign_id, d.location_id, "
    "d.outcome, d.answered, d.is_pseudo "
    "FROM agents_daily d WHERE d.day >= %(rs)s AND d.day < %(re)s "
    "UNION ALL "
    "SELECT r.started_at, r.agent_id, r.campaign_id, r.location_id, r.outcome, r.answered, r.is_pseudo "
    "FROM calls r WHERE r.agent_id IS NOT NULL AND ((r.started_at >= %(start)s AND r.started_at < %(lo_end)s) "
    "OR (r.started_at >= %(hi_start)s AND r.started_at < %(end)s))"
    ") c"
)


def _rollup_window(f: Filters) -> dict:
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


def _use_rollup(cur, f: Filters, wanted: bool) -> bool:
    return wanted and reconcile.range_is_clean(f.start, f.end, f.include_pseudo) and _check_rollup(cur)["ok"]


def _scope(f: Filters, rollup: bool) -> tuple[sql.Composable, sql.Composable, dict]:
    where, params = _where(f)
    if not rollup:
        return where, CALLS_BASE, params
    return where, ROLLUP_BASE, {**params, **_rollup_window(f)}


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
        rollup = _use_rollup(cur, f, True)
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
        rollup = _use_rollup(cur, f, True)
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
        rollup = _use_rollup(cur, f, True)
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
        rollup = _use_rollup(cur, f, granularity == "day")
        where, base, params = _scope(f, rollup)
        step = "1 hour" if granularity == "hour" else "1 day"
        params.update({"gran": granularity, "step": step})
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
                SELECT generate_series(
                    date_trunc(%(gran)s, %(start)s::timestamptz),
                    date_trunc(%(gran)s, %(end)s::timestamptz - interval '1 second'),
                    %(step)s::interval
                ) AS bucket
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
        rollup = _use_rollup(cur, f, granularity == "day")
        where, base, params = _scope(f, rollup)
        step = "1 hour" if granularity == "hour" else "1 day"
        params.update({"gran": granularity, "step": step})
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
                SELECT generate_series(
                    date_trunc(%(gran)s, %(start)s::timestamptz),
                    date_trunc(%(gran)s, %(end)s::timestamptz - interval '1 second'),
                    %(step)s::interval
                ) AS bucket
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
        ).format(ctes=ctes, outcome=OUTCOME_EXPR, base=base, where=where)
        cur.execute(query, {**spend_params, **params})
        return cur.fetchall()


def get_source_history(f: Filters, granularity: str) -> list[dict]:
    with cursor() as cur:
        rollup = _use_rollup(cur, f, granularity == "day")
        where, base, params = _scope(f, rollup)
        step = "1 hour" if granularity == "hour" else "1 day"
        params.update({"gran": granularity, "step": step})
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
                SELECT generate_series(
                    date_trunc(%(gran)s, %(start)s::timestamptz),
                    date_trunc(%(gran)s, %(end)s::timestamptz - interval '1 second'),
                    %(step)s::interval
                ) AS bucket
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
        ).format(source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, outcome=OUTCOME_EXPR, base=base, where=where)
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


FILTERED = sql.SQL(
    "SELECT c.call_id, c.started_at, c.duration_seconds, c.caller_number_hash, c.answered, c.revenue_usd, c.agent_id, "
    "{outcome} AS outcome, {source_id} AS source_id, {source} AS source, l.timezone AS timezone "
    "{base} WHERE {where}"
)
DURATION_BANDS = (30, 60, 120, 240, 360)
VALUE_BIN = 100
FOLLOW_UP_DAYS = 7
ROLLUP_INSIGHT_DAYS = 30
PERCENTILES = {"p10": 0.1, "p25": 0.25, "p50": 0.5, "p75": 0.75, "p90": 0.9}


def _rows(cur, query, params: dict) -> list[dict]:
    cur.execute(query, params)
    return cur.fetchall()


LATEST_CALL = sql.SQL("(SELECT max(started_at) FROM calls WHERE (%(incl)s OR NOT is_pseudo))")
JOURNEY_READY = "SELECT EXISTS (SELECT 1 FROM call_journey_state WHERE follow_up_days = %(follow)s) AS ok"


def _journey_ready(cur, params: dict) -> bool:
    cur.execute("SELECT to_regclass('public.call_journey_state') IS NOT NULL AS present")
    if not one(cur)["present"]:
        return False
    cur.execute(JOURNEY_READY, params)
    return bool(one(cur)["ok"])


def _json_rows(query: sql.Composable, order: LiteralString) -> sql.Composed:
    return sql.SQL("(SELECT COALESCE(json_agg(x ORDER BY {order}), '[]'::json) FROM ({query}) x)").format(
        order=sql.SQL(order), query=query
    )


def _json_row(query: sql.Composable) -> sql.Composed:
    return sql.SQL("(SELECT row_to_json(x) FROM ({query}) x)").format(query=query)


FOLLOWUP_ORIGINS = ("missed", "voicemail")
FOLLOWUP_FIELDS = (
    ("total", "true"),
    ("callback_24h", "c.callback_24h"),
    ("callback_7d", "c.callback_7d"),
    ("booked_7d", "c.booked_7d"),
)
CALLS_TO_BOOK = range(1, 6)
DAYS_TO_BOOK = range(0, 11)
DAYS_BUCKET = (
    "CASE WHEN c.days_to_book <= 7 THEN c.days_to_book WHEN c.days_to_book <= 14 THEN 8 "
    "WHEN c.days_to_book <= 30 THEN 9 ELSE 10 END"
)


def _journey_pass() -> sql.Composable:
    fields: list[sql.Composable] = []
    for origin in FOLLOWUP_ORIGINS:
        for name, cond in FOLLOWUP_FIELDS:
            fields.append(
                sql.SQL("count(*) FILTER (WHERE c.o = {} AND c.full_window AND {}) AS {}").format(
                    sql.Literal(origin), sql.SQL(cast(LiteralString, cond)), sql.Identifier(f"{origin}_{name}")
                )
            )
    for returning in (True, False):
        scope = sql.SQL("c.answered AND c.is_returning = {}").format(sql.Literal(returning))
        tag = "returning" if returning else "new"
        fields += [
            sql.SQL("count(*) FILTER (WHERE {}) AS {}").format(scope, sql.Identifier(f"{tag}_calls")),
            sql.SQL("count(*) FILTER (WHERE {} AND c.o = 'booked') AS {}").format(
                scope, sql.Identifier(f"{tag}_booked")
            ),
            sql.SQL("COALESCE(sum(c.revenue_usd) FILTER (WHERE {}), 0)::float8 AS {}").format(
                scope, sql.Identifier(f"{tag}_revenue")
            ),
        ]
    for k in CALLS_TO_BOOK:
        fields.append(
            sql.SQL("count(*) FILTER (WHERE c.first_booking AND least(c.calls_to_book, 5) = {}) AS {}").format(
                sql.Literal(k), sql.Identifier(f"calls_{k}")
            )
        )
    for k in DAYS_TO_BOOK:
        fields.append(
            sql.SQL("count(*) FILTER (WHERE c.first_booking AND {} = {}) AS {}").format(
                sql.SQL(DAYS_BUCKET), sql.Literal(k), sql.Identifier(f"days_{k}")
            )
        )
    return sql.SQL(", ").join(fields)


def _journey_sections(where: sql.Composable) -> dict[str, sql.Composable]:
    scope = sql.SQL("FROM call_journey c WHERE c.include_pseudo = %(incl)s AND {where}").format(where=where)
    return {
        "open_leads": _json_rows(
            sql.SQL(
                "SELECT source_id, count(*) AS open_leads FROM ("
                'SELECT DISTINCT ON (COALESCE(c.caller_number_hash, c.call_id) COLLATE "C") '
                "{source_id} AS source_id {scope} "
                "AND {outcome} = 'qualified_lead' AND NOT c.booked_later "
                'ORDER BY COALESCE(c.caller_number_hash, c.call_id) COLLATE "C", c.started_at DESC, c.call_id'
                ") o GROUP BY 1"
            ).format(source_id=SOURCE_ID_EXPR, scope=scope, outcome=OUTCOME_EXPR),
            "source_id",
        ),
        "journey": _json_row(
            sql.SQL(
                "SELECT {fields} FROM (SELECT c.*, {outcome} AS o, "
                "c.started_at <= {latest} - make_interval(days => %(follow)s) AS full_window {scope}) c"
            ).format(fields=_journey_pass(), outcome=OUTCOME_EXPR, latest=LATEST_CALL, scope=scope)
        ),
    }


def _journey_result(j: dict) -> dict:
    out: dict = {origin: {name: j[f"{origin}_{name}"] for name, _ in FOLLOWUP_FIELDS} for origin in FOLLOWUP_ORIGINS}
    out["segments"] = [
        {
            "is_returning": returning,
            "calls": j[f"{tag}_calls"],
            "booked": j[f"{tag}_booked"],
            "revenue": j[f"{tag}_revenue"],
        }
        for returning, tag in ((False, "new"), (True, "returning"))
        if j[f"{tag}_calls"]
    ]
    out["calls_to_book"] = [{"key": k, "count": j[f"calls_{k}"]} for k in CALLS_TO_BOOK if j[f"calls_{k}"]]
    out["days_to_book"] = [{"key": k, "count": j[f"days_{k}"]} for k in DAYS_TO_BOOK if j[f"days_{k}"]]
    return out


def _query(ctes: list[sql.Composable], sections: dict[str, sql.Composable]) -> sql.Composed:
    return sql.SQL("WITH {ctes} SELECT json_build_object({fields}) AS result").format(
        ctes=sql.SQL(", ").join(ctes),
        fields=sql.SQL(", ").join(sql.SQL("{}, {}").format(sql.Literal(k), v) for k, v in sections.items()),
    )


def _insights_query(filtered: sql.Composable, where: sql.Composable, journey: bool) -> sql.Composed:
    edges = sql.SQL(" ").join(
        sql.SQL("WHEN duration_seconds < {} THEN {}").format(sql.Literal(edge), sql.Literal(i))
        for i, edge in enumerate(DURATION_BANDS)
    )
    sections: dict[str, sql.Composable] = {
        "duration": _json_rows(
            sql.SQL(
                "SELECT outcome, count(*) AS calls, avg(duration_seconds)::float8 AS mean, "
                "percentile_cont(0.1) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p10, "
                "percentile_cont(0.25) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p25, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p50, "
                "percentile_cont(0.75) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p75, "
                "percentile_cont(0.9) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p90 "
                "FROM f GROUP BY 1"
            ),
            "outcome",
        ),
        "duration_bands": _json_rows(
            sql.SQL(
                "SELECT CASE {edges} ELSE {last} END AS band, count(*) AS calls, "
                "count(*) FILTER (WHERE outcome = 'booked') AS booked FROM f WHERE answered GROUP BY 1"
            ).format(edges=edges, last=sql.Literal(len(DURATION_BANDS))),
            "band",
        ),
        "sources": _json_rows(
            sql.SQL(
                "SELECT source_id, source, count(*) AS calls, "
                "count(*) FILTER (WHERE answered) AS answered, count(*) FILTER (WHERE outcome = 'booked') AS booked, "
                "count(*) FILTER (WHERE outcome = 'qualified_lead') AS qualified_leads, "
                "COALESCE(sum(revenue_usd), 0)::float8 AS revenue FROM f GROUP BY 1, 2"
            ),
            "calls DESC, source_id",
        ),
        "heatmap": _json_rows(
            sql.SQL(
                "SELECT extract(isodow FROM started_at AT TIME ZONE COALESCE(timezone, 'UTC'))::int AS weekday, "
                "extract(hour FROM started_at AT TIME ZONE COALESCE(timezone, 'UTC'))::int AS hour, count(*) AS calls, "
                "count(*) FILTER (WHERE answered) AS answered FROM f GROUP BY 1, 2"
            ),
            "weekday, hour",
        ),
        "value_bins": _json_rows(
            sql.SQL(
                "SELECT least(floor(revenue_usd / {w}), 10)::int AS key, count(*) AS count "
                "FROM f WHERE outcome = 'booked' AND revenue_usd IS NOT NULL GROUP BY 1"
            ).format(w=sql.Literal(VALUE_BIN)),
            "key",
        ),
        "value_stats": _json_row(
            sql.SQL(
                "SELECT count(*) AS bookings, COALESCE(avg(revenue_usd), 0)::float8 AS mean, "
                "COALESCE(percentile_cont(0.5) WITHIN GROUP (ORDER BY revenue_usd), 0)::float8 AS median "
                "FROM f WHERE outcome = 'booked' AND revenue_usd IS NOT NULL"
            )
        ),
        "agents": _json_rows(
            sql.SQL(
                "SELECT f.agent_id, count(*) AS calls, count(*) FILTER (WHERE f.outcome = 'booked') AS booked, "
                "COALESCE(sum(f.revenue_usd), 0)::float8 AS revenue, sum(sr.rate)::float8 AS expected_booked, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY f.duration_seconds)::float8 AS median_duration "
                "FROM f JOIN (SELECT source_id, count(*) FILTER (WHERE outcome = 'booked')::float8 / count(*) AS rate "
                "FROM f WHERE answered GROUP BY 1) sr ON sr.source_id = f.source_id "
                "WHERE f.answered AND f.agent_id IS NOT NULL GROUP BY 1"
            ),
            "agent_id",
        ),
    }
    if journey:
        sections.update(_journey_sections(where))
    return _query([sql.SQL("f AS MATERIALIZED ({})").format(filtered)], sections)


def _sums(columns: tuple[str, ...], alias: str = "c") -> sql.Composable:
    return sql.SQL("ARRAY[{}]").format(
        sql.SQL(", ").join(
            sql.SQL("COALESCE(sum({}.{}), 0)").format(sql.Identifier(alias), sql.Identifier(name)) for name in columns
        )
    )


def _flags(columns: tuple[str, ...], expression: str) -> sql.Composable:
    return sql.SQL(", ").join(
        sql.SQL("(({}) IS NOT DISTINCT FROM {})::int AS {}").format(
            sql.SQL(cast(LiteralString, expression)), sql.Literal(i), sql.Identifier(n)
        )
        for i, n in enumerate(columns)
    )


def _rollup_rows(table: str, columns: tuple[str, ...], agent: bool) -> sql.Composable:
    names = sql.SQL(", ").join(sql.Identifier(n) for n in columns)
    edge_flags = [_flags(buckets.DURATION_COLUMNS, buckets.duration_bucket_sql("r.duration_seconds"))]
    if not agent:
        edge_flags = [
            _flags(buckets.HOUR_COLUMNS, buckets.hour_sql("r.started_at")),
            *edge_flags,
            _flags(
                buckets.VALUE_COLUMNS,
                f"CASE WHEN r.outcome = 'booked' AND r.revenue_usd IS NOT NULL "
                f"THEN {buckets.value_bucket_sql('r.revenue_usd')} END",
            ),
        ]
    agent_col = sql.SQL("d.agent_id, ") if agent else sql.SQL("")
    agent_raw = sql.SQL("r.agent_id, ") if agent else sql.SQL("")
    agent_filter = sql.SQL(" AND r.agent_id IS NOT NULL") if agent else sql.SQL("")
    return sql.SQL(
        "SELECT (d.day::timestamp AT TIME ZONE 'UTC') AS started_at, d.day, {agent_col}d.campaign_id, d.location_id, "
        "d.outcome, d.answered, d.is_pseudo, d.calls AS n, d.revenue AS revenue_usd, d.duration_seconds AS seconds, "
        "{names} FROM {table} d WHERE d.day >= %(rs)s AND d.day < %(re)s "
        "UNION ALL "
        "SELECT r.started_at, (r.started_at AT TIME ZONE 'UTC')::date, {agent_raw}r.campaign_id, r.location_id, "
        "r.outcome, r.answered, r.is_pseudo, 1, r.revenue_usd, r.duration_seconds, {flags} "
        "FROM calls r WHERE ((r.started_at >= %(start)s AND r.started_at < %(lo_end)s) "
        "OR (r.started_at >= %(hi_start)s AND r.started_at < %(end)s)){agent_filter}"
    ).format(
        agent_col=agent_col,
        agent_raw=agent_raw,
        names=names,
        table=sql.Identifier(table),
        flags=sql.SQL(", ").join(edge_flags),
        agent_filter=agent_filter,
    )


def _insights_rollup_query(where: sql.Composable, journey: bool) -> sql.Composed:
    everything = buckets.HOUR_COLUMNS + buckets.DURATION_COLUMNS + buckets.VALUE_COLUMNS
    wide = sql.SQL(
        "w AS MATERIALIZED (SELECT c.*, {outcome} AS label, {source_id} AS source_id, {source} AS source, "
        "l.timezone AS timezone FROM ({rows}) c "
        "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
        "LEFT JOIN locations l ON l.location_id = c.location_id WHERE {where})"
    ).format(
        outcome=OUTCOME_EXPR,
        source_id=SOURCE_ID_EXPR,
        source=SOURCE_EXPR,
        rows=_rollup_rows("calls_daily", everything, agent=False),
        where=where,
    )
    agents_wide = sql.SQL(
        "aw AS MATERIALIZED (SELECT c.*, {outcome} AS label, {source_id} AS source_id FROM ({rows}) c "
        "WHERE {where} AND c.answered)"
    ).format(
        outcome=OUTCOME_EXPR,
        source_id=SOURCE_ID_EXPR,
        rows=_rollup_rows("agents_daily", buckets.DURATION_COLUMNS, agent=True),
        where=where,
    )
    hours = sql.SQL(", ").join(
        sql.SQL("({}, g.{})").format(sql.Literal(i), sql.Identifier(n)) for i, n in enumerate(buckets.HOUR_COLUMNS)
    )
    hour_sums = sql.SQL(", ").join(sql.SQL("sum(c.{0}) AS {0}").format(sql.Identifier(n)) for n in buckets.HOUR_COLUMNS)
    sections: dict[str, sql.Composable] = {
        "durations": _json_rows(
            sql.SQL(
                "SELECT c.label AS outcome, c.answered, sum(c.n) AS calls, sum(c.seconds)::float8 AS seconds, "
                "{hist} AS hist FROM w c GROUP BY 1, 2"
            ).format(hist=_sums(buckets.DURATION_COLUMNS)),
            "outcome, answered",
        ),
        "sources": _json_rows(
            sql.SQL(
                "SELECT c.source_id, c.source, sum(c.n) AS calls, "
                "COALESCE(sum(c.n) FILTER (WHERE c.answered), 0) AS answered, "
                "COALESCE(sum(c.n) FILTER (WHERE c.label = 'booked'), 0) AS booked, "
                "COALESCE(sum(c.n) FILTER (WHERE c.label = 'qualified_lead'), 0) AS qualified_leads, "
                "COALESCE(sum(c.revenue_usd), 0)::float8 AS revenue FROM w c GROUP BY 1, 2"
            ),
            "calls DESC, source_id",
        ),
        "heatmap": _json_rows(
            sql.SQL(
                "SELECT extract(isodow FROM t.lt)::int AS weekday, extract(hour FROM t.lt)::int AS hour, "
                "sum(x.n) AS calls, COALESCE(sum(x.n) FILTER (WHERE g.answered), 0) AS answered "
                "FROM (SELECT c.day, c.timezone, c.answered, {hour_sums} FROM w c GROUP BY 1, 2, 3) g "
                "CROSS JOIN LATERAL (VALUES {hours}) x(hr, n) "
                "CROSS JOIN LATERAL (SELECT ((g.day + make_interval(hours => x.hr))::timestamp AT TIME ZONE 'UTC') "
                "AT TIME ZONE COALESCE(g.timezone, 'UTC') AS lt) t "
                "WHERE x.n <> 0 GROUP BY 1, 2"
            ).format(hour_sums=hour_sums, hours=hours),
            "weekday, hour",
        ),
        "values": _json_row(
            sql.SQL(
                "SELECT {hist} AS hist, COALESCE(sum(c.revenue_usd) FILTER (WHERE c.label = 'booked'), 0)::float8 "
                "AS revenue FROM w c"
            ).format(hist=_sums(buckets.VALUE_COLUMNS))
        ),
        "agents": _json_rows(
            sql.SQL(
                "SELECT a.agent_id, a.source_id, sum(a.n) AS calls, "
                "COALESCE(sum(a.n) FILTER (WHERE a.label = 'booked'), 0) AS booked, "
                "COALESCE(sum(a.revenue_usd), 0)::float8 AS revenue, max(sr.rate) AS rate, {hist} AS hist "
                "FROM aw a JOIN (SELECT c.source_id, (sum(c.n) FILTER (WHERE c.label = 'booked'))::float8 "
                "/ sum(c.n) AS rate FROM w c WHERE c.answered GROUP BY 1) sr ON sr.source_id = a.source_id "
                "GROUP BY 1, 2"
            ).format(hist=_sums(buckets.DURATION_COLUMNS, "a")),
            "agent_id, source_id",
        ),
    }
    if journey:
        sections.update(_journey_sections(where))
    return _query([wide, agents_wide], sections)


def _spread(edges: tuple[int, ...], hist: list[int]) -> dict[str, float]:
    return {k: round(buckets.estimate(edges, hist, share), 2) for k, share in PERCENTILES.items()}


def _from_rollups(result: dict) -> dict:
    by_outcome: dict[str, dict] = {}
    answered_hist = [0] * len(buckets.DURATION_EDGES)
    booked_hist = [0] * len(buckets.DURATION_EDGES)
    for r in result.pop("durations"):
        o = by_outcome.setdefault(r["outcome"], {"calls": 0, "seconds": 0.0, "hist": [0] * len(r["hist"])})
        o["calls"] += r["calls"]
        o["seconds"] += r["seconds"]
        o["hist"] = [a + b for a, b in zip(o["hist"], r["hist"], strict=True)]
        if r["answered"]:
            answered_hist = [a + b for a, b in zip(answered_hist, r["hist"], strict=True)]
            if r["outcome"] == "booked":
                booked_hist = [a + b for a, b in zip(booked_hist, r["hist"], strict=True)]
    result["duration"] = [
        {
            "outcome": k,
            "calls": o["calls"],
            "mean": o["seconds"] / o["calls"],
            **_spread(buckets.DURATION_EDGES, o["hist"]),
        }
        for k, o in sorted(by_outcome.items())
        if o["calls"]
    ]
    bands = [0, *DURATION_BANDS]
    band_rows = []
    for i, low in enumerate(bands):
        high = bands[i + 1] if i + 1 < len(bands) else None
        picked = [j for j, edge in enumerate(buckets.DURATION_EDGES) if edge >= low and (high is None or edge < high)]
        calls = sum(answered_hist[j] for j in picked)
        if calls:
            band_rows.append({"band": i, "calls": calls, "booked": sum(booked_hist[j] for j in picked)})
    result["duration_bands"] = band_rows
    values = result.pop("values")
    hist = values["hist"]
    bins: dict[int, int] = {}
    for j, n in enumerate(hist):
        if n:
            key = min(buckets.VALUE_EDGES[j] // VALUE_BIN, 10)
            bins[key] = bins.get(key, 0) + n
    result["value_bins"] = [{"key": k, "count": v} for k, v in sorted(bins.items())]
    bookings = sum(hist)
    result["value_stats"] = {
        "bookings": bookings,
        "mean": values["revenue"] / bookings if bookings else 0.0,
        "median": round(buckets.estimate(buckets.VALUE_EDGES, hist, 0.5), 2) if bookings else 0.0,
    }
    agents: dict[str, dict] = {}
    for r in result.pop("agents"):
        a = agents.setdefault(
            r["agent_id"],
            {"calls": 0, "booked": 0, "revenue": 0.0, "expected_booked": 0.0, "hist": [0] * len(r["hist"])},
        )
        a["calls"] += r["calls"]
        a["booked"] += r["booked"]
        a["revenue"] += r["revenue"]
        a["expected_booked"] += r["calls"] * (r["rate"] or 0.0)
        a["hist"] = [x + y for x, y in zip(a["hist"], r["hist"], strict=True)]
    result["agents"] = [
        {
            "agent_id": k,
            "calls": a["calls"],
            "booked": a["booked"],
            "revenue": a["revenue"],
            "expected_booked": a["expected_booked"],
            "median_duration": round(buckets.estimate(buckets.DURATION_EDGES, a["hist"], 0.5), 2),
        }
        for k, a in sorted(agents.items())
    ]
    return result


LOCATION_ZONES = sql.SQL("SELECT timezone FROM locations")
WHOLE_HOUR_OFFSETS = sql.SQL(
    "SELECT COALESCE(bool_and(extract(minute FROM (v.t AT TIME ZONE COALESCE(z.timezone, 'UTC')) "
    "- (v.t AT TIME ZONE 'UTC')) = 0), true) AS ok "
    "FROM ({zones}) z CROSS JOIN (SELECT generate_series(%(start)s::timestamptz, %(end)s::timestamptz, "
    "interval '1 day') AS t UNION ALL SELECT %(end)s::timestamptz) v"
)


def _whole_hour_offsets(cur, f: Filters, zones: sql.Composable = LOCATION_ZONES, params: dict | None = None) -> bool:
    cur.execute(WHOLE_HOUR_OFFSETS.format(zones=zones), {"start": f.start, "end": f.end, **(params or {})})
    return bool(one(cur)["ok"])


def _use_insight_rollup(cur, f: Filters) -> bool:
    return (
        f.end - f.start > timedelta(days=ROLLUP_INSIGHT_DAYS)
        and _use_rollup(cur, f, True)
        and _whole_hour_offsets(cur, f)
    )


def get_insights(f: Filters) -> dict:
    where, params = _where(f)
    params["incl"] = f.include_pseudo
    params["follow"] = FOLLOW_UP_DAYS
    with cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '20s'")
        journey = _journey_ready(cur, params)
        rollup = _use_insight_rollup(cur, f)
        if rollup:
            params.update(_rollup_window(f))
            query = _insights_rollup_query(where, journey)
        else:
            filtered = FILTERED.format(
                outcome=OUTCOME_EXPR, source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, base=BASE, where=where
            )
            query = _insights_query(filtered, where, journey)
        cur.execute(query, params)
        result = one(cur)["result"]
    if rollup:
        result = _from_rollups(result)
    found = {r["band"]: r for r in result.pop("duration_bands")}
    result["duration_bands"] = [
        found.get(i, {"band": i, "calls": 0, "booked": 0}) for i in range(len(DURATION_BANDS) + 1)
    ]
    open_leads = {r["source_id"]: r["open_leads"] for r in result.pop("open_leads", None) or []}
    for row in result["sources"]:
        row["open_leads"] = open_leads.get(row["source_id"], 0) if journey else None
    if journey:
        result.update(_journey_result(result.pop("journey")))
    else:
        for key in ("missed", "voicemail", "calls_to_book", "days_to_book", "segments"):
            result[key] = None
    result["estimated"] = rollup
    result["journey_status"] = "ready" if journey else "updating"
    return result


def get_data_quality() -> dict:
    with cursor() as cur:
        checks = _rows(
            cur,
            "SELECT check_name, label, severity, rows, total, detail, loaded_at FROM load_audit ORDER BY position",
            {},
        )
        by_source = _rows(
            cur,
            sql.SQL(
                "SELECT {source_id} AS source_id, {source} AS source, count(*) AS calls, "
                "count(*) FILTER (WHERE c.dq_flag IS NOT NULL) AS flagged "
                "{base} WHERE NOT c.is_pseudo GROUP BY 1, 2 ORDER BY 4 DESC, 3 DESC"
            ).format(source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, base=BASE),
            {},
        )
        flags = _rows(
            cur,
            "SELECT dq_flag AS flag, count(*) AS rows FROM calls WHERE NOT is_pseudo AND dq_flag IS NOT NULL "
            "GROUP BY 1 ORDER BY 2 DESC",
            {},
        )
    return {"checks": checks, "by_source": by_source, "flags": flags}
