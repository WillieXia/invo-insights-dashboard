from copy import deepcopy
from dataclasses import replace
from datetime import UTC, timedelta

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


def _counts() -> sql.Composable:
    return sql.SQL(", ").join(
        sql.SQL("COALESCE(sum(n) FILTER (WHERE outcome = {}), 0)::bigint AS {}").format(
            sql.Literal(o), sql.Identifier(o)
        )
        for o in OUTCOMES
    )


def _zeroed(alias: str) -> sql.Composable:
    return sql.SQL(", ").join(
        sql.SQL("COALESCE({a}.{c}, 0) AS {c}").format(a=sql.Identifier(alias), c=sql.Identifier(c))
        for c in ("calls", "answered", *OUTCOMES)
    )


def get_breakdown(f: Filters, by: str) -> list[dict]:
    return _source_breakdown(f) if by == "source" else _office_breakdown(f)


def _source_breakdown(f: Filters) -> list[dict]:
    with cursor() as cur:
        rollup = use_rollup(cur, f, True)
        where, base, params = _scope(f, rollup)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            source_spend AS (SELECT campaign_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            f AS (
                SELECT {source_id} AS key, cm.name, cm.channel, c.n, c.answered, {outcome} AS outcome,
                       c.revenue_usd, COALESCE(cm.daily_budget_usd > 0, false) AS paid
                {base} WHERE {where}
            ),
            matched AS (
                SELECT key,
                       COALESCE(max(name), {unattributed}) AS label,
                       COALESCE(max(channel), 'unattributed') AS channel,
                       COALESCE(sum(n), 0)::bigint AS calls,
                       COALESCE(sum(n) FILTER (WHERE answered), 0)::bigint AS answered,
                       {counts},
                       COALESCE(sum(revenue_usd), 0)::float8 AS revenue,
                       COALESCE(sum(n) FILTER (WHERE paid AND outcome = 'booked'), 0)::bigint AS paid_booked,
                       COALESCE(sum(revenue_usd) FILTER (WHERE paid), 0)::float8 AS paid_revenue
                FROM f
                GROUP BY 1
            )
            SELECT COALESCE(m.key, ss.campaign_id) AS key,
                   COALESCE(m.label, cm.name) AS label,
                   COALESCE(m.channel, cm.channel) AS channel,
                   NULL::text AS timezone,
                   {zeroed},
                   COALESCE(m.revenue, 0)::float8 AS revenue,
                   COALESCE(m.paid_booked, 0) AS paid_booked,
                   COALESCE(m.paid_revenue, 0)::float8 AS paid_revenue,
                   COALESCE(ss.spend, 0)::float8 AS spend,
                   NULL::bigint AS agents
            FROM matched m
            FULL JOIN source_spend ss ON ss.campaign_id = m.key
            LEFT JOIN campaigns cm ON cm.campaign_id = ss.campaign_id
            ORDER BY calls DESC, label
            """
        ).format(
            ctes=ctes,
            source_id=SOURCE_ID_EXPR,
            outcome=OUTCOME_EXPR,
            unattributed=sql.Literal(UNATTRIBUTED),
            counts=_counts(),
            zeroed=_zeroed("m"),
            base=base,
            where=where,
        )
        cur.execute(query, {**spend_params, **params})
        return cur.fetchall()


def _office_breakdown(f: Filters) -> list[dict]:
    with cursor() as cur:
        rollup = use_rollup(cur, f, True)
        where, base, params = _scope(f, rollup)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            office_spend AS (SELECT location_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            f AS (
                SELECT c.location_id, c.n, c.answered, {outcome} AS outcome, c.revenue_usd,
                       COALESCE(cm.daily_budget_usd > 0, false) AS paid
                {base} WHERE {where}
            ),
            metrics AS (
                SELECT location_id,
                       COALESCE(sum(n), 0)::bigint AS calls,
                       COALESCE(sum(n) FILTER (WHERE answered), 0)::bigint AS answered,
                       {counts},
                       COALESCE(sum(revenue_usd), 0)::float8 AS revenue,
                       COALESCE(sum(n) FILTER (WHERE paid AND outcome = 'booked'), 0)::bigint AS paid_booked,
                       COALESCE(sum(revenue_usd) FILTER (WHERE paid), 0)::float8 AS paid_revenue
                FROM f
                GROUP BY 1
            ),
            office_agents AS (
                SELECT c.location_id, count(DISTINCT c.agent_id) AS agents
                {agents_base} WHERE {where} AND c.agent_id IS NOT NULL
                GROUP BY 1
            )
            SELECT l.location_id AS key, l.name AS label, NULL::text AS channel, l.timezone,
                   {zeroed},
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
            outcome=OUTCOME_EXPR,
            counts=_counts(),
            zeroed=_zeroed("m"),
            base=base,
            agents_base=AGENTS_ROLLUP if rollup else AGENTS_CALLS,
            where=where,
        )
        cur.execute(query, {**spend_params, **params})
        return cur.fetchall()


def get_series(f: Filters, granularity: str, by: str) -> list[dict]:
    split = by == "source"
    with cursor() as cur:
        rollup, where, base, params = _series_scope(cur, f, granularity)
        ctes, spend_params = _spend_ctes(f, rollup)
        query = sql.SQL(
            """
            WITH {ctes},
            campaign_spend AS (SELECT campaign_id, sum(spend) AS spend FROM allocated GROUP BY 1),
            rates AS (
                SELECT cs.campaign_id, s.lo, s.hi,
                       cs.spend / NULLIF(extract(epoch FROM s.hi - s.lo), 0) AS per_second
                FROM campaign_spend cs
                JOIN spans s ON s.campaign_id = cs.campaign_id
            ),
            f AS (
                SELECT date_trunc(%(gran)s, c.started_at) AS bucket,
                       {key} AS key,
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
                SELECT b.bucket, {rate_key} AS key,
                       sum(r.per_second * extract(epoch FROM
                           least(b.bucket + %(step)s::interval, r.hi) - greatest(b.bucket, r.lo))) AS spend
                FROM series b
                JOIN rates r ON r.lo < b.bucket + %(step)s::interval AND r.hi > b.bucket
                GROUP BY 1, 2
            ),
            keys AS (
                {keys}
            ),
            agg AS (
                SELECT bucket, key,
                       COALESCE(sum(n), 0)::bigint AS calls,
                       COALESCE(sum(n) FILTER (WHERE answered), 0)::bigint AS answered,
                       {counts},
                       COALESCE(sum(revenue_usd), 0)::float8 AS revenue,
                       COALESCE(sum(n) FILTER (WHERE paid), 0)::bigint AS paid_calls,
                       COALESCE(sum(n) FILTER (WHERE paid AND outcome = 'booked'), 0)::bigint AS paid_booked,
                       COALESCE(sum(revenue_usd) FILTER (WHERE paid), 0)::float8 AS paid_revenue
                FROM f
                GROUP BY 1, 2
            )
            SELECT b.bucket, k.key, {label} AS label,
                   {zeroed},
                   COALESCE(a.revenue, 0)::float8 AS revenue,
                   COALESCE(a.paid_calls, 0) AS paid_calls,
                   COALESCE(a.paid_booked, 0) AS paid_booked,
                   COALESCE(a.paid_revenue, 0)::float8 AS paid_revenue,
                   COALESCE(bs.spend, 0)::float8 AS spend
            FROM series b
            CROSS JOIN keys k
            LEFT JOIN agg a ON a.bucket = b.bucket AND a.key IS NOT DISTINCT FROM k.key
            LEFT JOIN bucket_spend bs ON bs.bucket = b.bucket AND bs.key IS NOT DISTINCT FROM k.key
            LEFT JOIN campaigns kc ON kc.campaign_id = k.key
            ORDER BY b.bucket, label
            """
        ).format(
            ctes=ctes,
            key=SOURCE_ID_EXPR if split else sql.SQL("NULL::text"),
            rate_key=sql.SQL("r.campaign_id") if split else sql.SQL("NULL::text"),
            keys=sql.SQL("SELECT key FROM f UNION SELECT campaign_id FROM rates")
            if split
            else sql.SQL("SELECT NULL::text AS key"),
            label=sql.SQL("CASE WHEN k.key = {id} THEN {name} ELSE COALESCE(kc.name, k.key) END").format(
                id=sql.Literal(UNATTRIBUTED_ID), name=sql.Literal(UNATTRIBUTED)
            )
            if split
            else sql.SQL("NULL::text"),
            outcome=OUTCOME_EXPR,
            series=SERIES,
            counts=_counts(),
            zeroed=_zeroed("a"),
            base=base,
            where=where,
        )
        cur.execute(query, {**spend_params, **params})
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


_data_quality_cache: dict[str, tuple[tuple, dict]] = {}


def get_cached_data_quality() -> dict:
    with cursor() as cur:
        cur.execute(
            "SELECT (SELECT version FROM calls_meta WHERE id) AS version, "
            "(SELECT max(loaded_at) FROM load_audit) AS audited"
        )
        r = one(cur)
    key = (r["version"], r["audited"])
    cached = _data_quality_cache.get("latest")
    if cached is not None and cached[0] == key:
        return deepcopy(cached[1])
    result = get_data_quality()
    _data_quality_cache["latest"] = (key, result)
    return deepcopy(result)
