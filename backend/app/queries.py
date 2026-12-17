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
BASE = sql.SQL(
    "FROM calls c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)
CALLS_BASE = sql.SQL(
    "FROM ("
    "SELECT r.started_at, r.campaign_id, r.location_id, r.outcome, r.answered, r.agent_id, "
    "r.is_pseudo, r.revenue_usd, 1::bigint AS n FROM calls r"
    ") c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
)
ROLLUP_BASE = sql.SQL(
    "FROM ("
    "SELECT (d.day::timestamp AT TIME ZONE 'UTC') AS started_at, d.campaign_id, d.location_id, d.outcome, "
    "d.answered, d.agent_id, "
    "d.is_pseudo, d.revenue AS revenue_usd, d.calls::bigint AS n "
    "FROM calls_daily d WHERE d.day >= %(rs)s AND d.day < %(re)s "
    "UNION ALL "
    "SELECT r.started_at, r.campaign_id, r.location_id, r.outcome, r.answered, r.agent_id, "
    "r.is_pseudo, r.revenue_usd, 1::bigint "
    "FROM calls r WHERE (r.started_at >= %(start)s AND r.started_at < %(lo_end)s) "
    "OR (r.started_at >= %(hi_start)s AND r.started_at < %(end)s)"
    ") c "
    "LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id "
    "LEFT JOIN locations l ON l.location_id = c.location_id"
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
                       COALESCE(sum(c.revenue_usd) FILTER (WHERE cm.daily_budget_usd > 0), 0)::float8 AS paid_revenue,
                       count(DISTINCT c.agent_id) AS agents
                {base} WHERE {where}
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
                   COALESCE(m.agents, 0) AS agents
            FROM locations l
            LEFT JOIN metrics m ON m.location_id = l.location_id
            LEFT JOIN office_spend os ON os.location_id = l.location_id
            WHERE m.location_id IS NOT NULL OR os.location_id IS NOT NULL
            ORDER BY revenue DESC, l.name
            """
        ).format(
            ctes=ctes,
            booked=_outcome_count("booked"),
            outcome=OUTCOME_EXPR,
            base=base,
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


def _rows(cur, query, params: dict) -> list[dict]:
    cur.execute(query, params)
    return cur.fetchall()


LATEST_CALL = sql.SQL("(SELECT max(started_at) FROM calls WHERE (%(incl)s OR NOT is_pseudo))")


def _followup(cur, outcome: str, params: dict, filtered: sql.Composable) -> dict:
    row = one(
        _run(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}), t AS ("
                "SELECT f.call_id, "
                "bool_or(n.started_at <= f.started_at + interval '24 hours') AS back24, "
                "bool_or(n.call_id IS NOT NULL) AS back7, "
                "bool_or(n.outcome = 'booked') AS booked7 "
                "FROM f LEFT JOIN calls n ON n.caller_number_hash = f.caller_number_hash "
                "AND n.started_at > f.started_at AND n.started_at <= f.started_at + make_interval(days => %(follow)s) "
                "AND (%(incl)s OR NOT n.is_pseudo) "
                "WHERE f.outcome = %(origin)s AND f.started_at <= {horizon} - make_interval(days => %(follow)s) "
                "GROUP BY f.call_id) "
                "SELECT count(*) AS total, count(*) FILTER (WHERE back24) AS callback_24h, "
                "count(*) FILTER (WHERE back7) AS callback_7d, count(*) FILTER (WHERE booked7) AS booked_7d FROM t"
            ).format(filtered=filtered, horizon=LATEST_CALL),
            {**params, "origin": outcome},
        )
    )
    return dict(row)


JOURNEY_JOIN = sql.SQL(
    "JOIN call_journey j ON j.include_pseudo = %(incl)s AND j.started_at = f.started_at AND j.call_id = f.call_id "
    "AND j.started_at >= %(start)s AND j.started_at < %(end)s"
)
JOURNEY_READY = "SELECT EXISTS (SELECT 1 FROM call_journey_state WHERE follow_up_days = %(follow)s) AS ok"


def _journey_ready(cur, params: dict) -> bool:
    cur.execute("SELECT to_regclass('public.call_journey_state') IS NOT NULL AS present")
    if not one(cur)["present"]:
        return False
    cur.execute(JOURNEY_READY, params)
    return bool(one(cur)["ok"])


def _followup_fast(cur, outcome: str, params: dict, filtered: sql.Composable) -> dict:
    row = one(
        _run(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}) SELECT count(*) AS total, "
                "count(*) FILTER (WHERE j.callback_24h) AS callback_24h, "
                "count(*) FILTER (WHERE j.callback_7d) AS callback_7d, "
                "count(*) FILTER (WHERE j.booked_7d) AS booked_7d "
                "FROM f {join} WHERE f.outcome = %(origin)s "
                "AND f.started_at <= {horizon} - make_interval(days => %(follow)s)"
            ).format(filtered=filtered, join=JOURNEY_JOIN, horizon=LATEST_CALL),
            {**params, "origin": outcome},
        )
    )
    return dict(row)


def _run(cur, query, params: dict):
    cur.execute(query, params)
    return cur


JOURNEYS = sql.SQL(
    "WITH f AS ({filtered}), first_booking AS ("
    "SELECT DISTINCT ON (c.caller_number_hash) c.caller_number_hash, c.call_id FROM calls c "
    "WHERE c.outcome = 'booked' AND (%(incl)s OR NOT c.is_pseudo) "
    "AND c.caller_number_hash IN (SELECT caller_number_hash FROM f WHERE outcome = 'booked') "
    "ORDER BY c.caller_number_hash, c.started_at, c.call_id), "
    "booked AS ("
    "SELECT f.caller_number_hash, f.started_at "
    "FROM f JOIN first_booking fb ON fb.call_id = f.call_id), "
    "j AS ("
    "SELECT b.caller_number_hash, b.started_at AS booked_at, "
    "count(a.call_id) FILTER (WHERE a.started_at <= b.started_at) AS calls_to_book, "
    "min(a.started_at) AS first_at "
    "FROM booked b JOIN calls a ON a.caller_number_hash = b.caller_number_hash AND (%(incl)s OR NOT a.is_pseudo) "
    "GROUP BY b.caller_number_hash, b.started_at), "
    "t AS (SELECT least(calls_to_book, 5)::int AS calls, "
    "CASE WHEN d <= 7 THEN d WHEN d <= 14 THEN 8 WHEN d <= 30 THEN 9 ELSE 10 END AS days "
    "FROM (SELECT calls_to_book, floor(extract(epoch FROM booked_at - first_at) / 86400)::int AS d FROM j) x)"
)
JOURNEYS_FAST = sql.SQL(
    "WITH f AS ({filtered}), t AS (SELECT least(calls_to_book, 5)::int AS calls, "
    "CASE WHEN d <= 7 THEN d WHEN d <= 14 THEN 8 WHEN d <= 30 THEN 9 ELSE 10 END AS days "
    "FROM (SELECT j.calls_to_book, j.days_to_book AS d FROM f {join} WHERE j.first_booking) x)"
)
OPEN_LEAD = sql.SQL(
    "f.outcome = 'qualified_lead' AND NOT EXISTS ("
    "SELECT 1 FROM calls b WHERE b.caller_number_hash = f.caller_number_hash AND b.outcome = 'booked' "
    "AND b.started_at >= f.started_at AND (%(incl)s OR NOT b.is_pseudo))"
)
RETURNING = sql.SQL(
    "EXISTS (SELECT 1 FROM calls a WHERE a.caller_number_hash = f.caller_number_hash "
    "AND a.started_at < f.started_at AND (%(incl)s OR NOT a.is_pseudo))"
)


def get_insights(f: Filters) -> dict:
    where, params = _where(f)
    params["incl"] = f.include_pseudo
    params["follow"] = FOLLOW_UP_DAYS
    filtered = FILTERED.format(
        outcome=OUTCOME_EXPR, source_id=SOURCE_ID_EXPR, source=SOURCE_EXPR, base=BASE, where=where
    )
    with cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '20s'")
        fast = _journey_ready(cur, params)
        join = JOURNEY_JOIN if fast else sql.SQL("")
        open_lead = sql.SQL("f.outcome = 'qualified_lead' AND NOT j.booked_later") if fast else OPEN_LEAD
        returning = sql.SQL("j.is_returning") if fast else RETURNING
        followup = _followup_fast if fast else _followup
        journey_sql = (
            JOURNEYS_FAST.format(filtered=filtered, join=JOURNEY_JOIN) if fast else JOURNEYS.format(filtered=filtered)
        )
        duration = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}) SELECT outcome, count(*) AS calls, avg(duration_seconds)::float8 AS mean, "
                "percentile_cont(0.1) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p10, "
                "percentile_cont(0.25) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p25, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p50, "
                "percentile_cont(0.75) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p75, "
                "percentile_cont(0.9) WITHIN GROUP (ORDER BY duration_seconds)::float8 AS p90 "
                "FROM f GROUP BY 1"
            ).format(filtered=filtered),
            params,
        )
        edges = sql.SQL(" ").join(
            sql.SQL("WHEN duration_seconds < {} THEN {}").format(sql.Literal(edge), sql.Literal(i))
            for i, edge in enumerate(DURATION_BANDS)
        )
        found = {
            r["band"]: r
            for r in _rows(
                cur,
                sql.SQL(
                    "WITH f AS ({filtered}) SELECT CASE {edges} ELSE {last} END AS band, count(*) AS calls, "
                    "count(*) FILTER (WHERE outcome = 'booked') AS booked FROM f WHERE answered GROUP BY 1"
                ).format(filtered=filtered, edges=edges, last=sql.Literal(len(DURATION_BANDS))),
                params,
            )
        }
        bands = [found.get(i, {"band": i, "calls": 0, "booked": 0}) for i in range(len(DURATION_BANDS) + 1)]
        sources = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}), o AS (SELECT DISTINCT ON (COALESCE(f.caller_number_hash, f.call_id)) "
                "f.source_id FROM f {join} WHERE {open_lead} "
                "ORDER BY COALESCE(f.caller_number_hash, f.call_id), f.started_at DESC, f.call_id), "
                "oc AS (SELECT source_id, count(*) AS open_leads FROM o GROUP BY 1), "
                "s AS (SELECT source_id, source, count(*) AS calls, "
                "count(*) FILTER (WHERE answered) AS answered, count(*) FILTER (WHERE outcome = 'booked') AS booked, "
                "count(*) FILTER (WHERE outcome = 'qualified_lead') AS qualified_leads, "
                "COALESCE(sum(revenue_usd), 0)::float8 AS revenue FROM f GROUP BY 1, 2) "
                "SELECT s.source_id, s.source, s.calls, s.answered, s.booked, s.qualified_leads, "
                "COALESCE(oc.open_leads, 0) AS open_leads, s.revenue "
                "FROM s LEFT JOIN oc USING (source_id) ORDER BY s.calls DESC, s.source_id"
            ).format(filtered=filtered, open_lead=open_lead, join=join),
            params,
        )
        heatmap = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}) "
                "SELECT extract(isodow FROM started_at AT TIME ZONE COALESCE(timezone, 'UTC'))::int AS weekday, "
                "extract(hour FROM started_at AT TIME ZONE COALESCE(timezone, 'UTC'))::int AS hour, count(*) AS calls, "
                "count(*) FILTER (WHERE answered) AS answered FROM f GROUP BY 1, 2 ORDER BY 1, 2"
            ).format(filtered=filtered),
            params,
        )
        missed = followup(cur, "missed", params, filtered)
        voicemail = followup(cur, "voicemail", params, filtered)
        journeys: dict[str, list[dict]] = {"calls": [], "days": []}
        for row in _rows(
            cur,
            sql.SQL(
                "{j} SELECT calls, days, count(*) AS count FROM t GROUP BY GROUPING SETS ((calls), (days)) "
                "ORDER BY calls, days"
            ).format(j=journey_sql),
            params,
        ):
            kind, key = ("calls", row["calls"]) if row["calls"] is not None else ("days", row["days"])
            journeys[kind].append({"key": key, "count": row["count"]})
        calls_to_book = journeys["calls"]
        days_to_book = journeys["days"]
        segments = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}) SELECT is_returning, count(*) AS calls, "
                "count(*) FILTER (WHERE outcome = 'booked') AS booked, "
                "COALESCE(sum(revenue_usd), 0)::float8 AS revenue "
                "FROM (SELECT f.*, {returning} AS is_returning FROM f {join} "
                "WHERE f.answered) t GROUP BY 1 ORDER BY 1"
            ).format(filtered=filtered, returning=returning, join=join),
            params,
        )
        values = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}) SELECT least(floor(revenue_usd / {w}), 10)::int AS key, count(*) AS count "
                "FROM f WHERE outcome = 'booked' AND revenue_usd IS NOT NULL GROUP BY 1 ORDER BY 1"
            ).format(filtered=filtered, w=sql.Literal(VALUE_BIN)),
            params,
        )
        value_stats = dict(
            one(
                _run(
                    cur,
                    sql.SQL(
                        "WITH f AS ({filtered}) SELECT count(*) AS bookings, "
                        "COALESCE(avg(revenue_usd), 0)::float8 AS mean, "
                        "COALESCE(percentile_cont(0.5) WITHIN GROUP (ORDER BY revenue_usd), 0)::float8 AS median "
                        "FROM f WHERE outcome = 'booked' AND revenue_usd IS NOT NULL"
                    ).format(filtered=filtered),
                    params,
                )
            )
        )
        agents = _rows(
            cur,
            sql.SQL(
                "WITH f AS ({filtered}), sr AS (SELECT source_id, "
                "count(*) FILTER (WHERE outcome = 'booked')::float8 / count(*) AS rate "
                "FROM f WHERE answered GROUP BY 1) "
                "SELECT f.agent_id, count(*) AS calls, count(*) FILTER (WHERE f.outcome = 'booked') AS booked, "
                "COALESCE(sum(f.revenue_usd), 0)::float8 AS revenue, sum(sr.rate)::float8 AS expected_booked, "
                "percentile_cont(0.5) WITHIN GROUP (ORDER BY f.duration_seconds)::float8 AS median_duration "
                "FROM f JOIN sr ON sr.source_id = f.source_id WHERE f.answered AND f.agent_id IS NOT NULL "
                "GROUP BY 1 ORDER BY 1"
            ).format(filtered=filtered),
            params,
        )
    return {
        "duration": duration,
        "duration_bands": bands,
        "sources": sources,
        "heatmap": heatmap,
        "missed": missed,
        "voicemail": voicemail,
        "calls_to_book": calls_to_book,
        "days_to_book": days_to_book,
        "segments": segments,
        "value_bins": values,
        "value_stats": value_stats,
        "agents": agents,
    }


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
