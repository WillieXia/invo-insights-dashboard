import threading
import time
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timedelta
from typing import LiteralString, cast

from psycopg import sql

from . import buckets, calls_meta, queries
from .db import cursor, one
from .filters import Filters
from .queries import BASE, DAY_START, DIMENSIONS, EDGE_CALLS, OUTCOME_EXPR, ROLLUP_DAYS, SOURCE_EXPR, SOURCE_ID_EXPR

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
CACHE_SIZE = 200
CACHE_SECONDS = 1800.0


LATEST_CALL = sql.SQL("(SELECT max(started_at) FROM calls WHERE (%(incl)s OR NOT is_pseudo))")
JOURNEY_BUILT = "SELECT max(built_at) AS built_at FROM call_journey_state WHERE follow_up_days = %(follow)s"

_cache: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()
_cache_lock = threading.Lock()


def _journey_built(cur, params: dict) -> datetime | None:
    cur.execute("SELECT to_regclass('public.call_journey_state') IS NOT NULL AS present")
    if not one(cur)["present"]:
        return None
    cur.execute(JOURNEY_BUILT, params)
    return one(cur)["built_at"]


def _cache_key(cur, f: Filters, built_at: datetime | None, rollup: bool) -> tuple | None:
    if built_at is None:
        return None
    meta = calls_meta.stored(cur)
    if meta is None or meta["version"] is None:
        return None
    return (f, FOLLOW_UP_DAYS, built_at, meta["version"], rollup)


def _cached(key: tuple | None) -> dict | None:
    if key is None:
        return None
    with _cache_lock:
        hit = _cache.get(key)
        if hit is None:
            return None
        stored_at, result = hit
        if time.monotonic() - stored_at > CACHE_SECONDS:
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return deepcopy(result)


def _remember(key: tuple | None, result: dict) -> None:
    if key is None:
        return
    with _cache_lock:
        _cache[key] = (time.monotonic(), deepcopy(result))
        _cache.move_to_end(key)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)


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
        "SELECT {day} AS started_at, d.day, {agent_col}d.campaign_id, d.location_id, "
        "d.outcome, d.answered, d.is_pseudo, d.calls AS n, d.revenue AS revenue_usd, d.duration_seconds AS seconds, "
        "{names} FROM {table} d WHERE {days} "
        "UNION ALL "
        "SELECT r.started_at, (r.started_at AT TIME ZONE 'UTC')::date, {agent_raw}r.campaign_id, r.location_id, "
        "r.outcome, r.answered, r.is_pseudo, 1, r.revenue_usd, r.duration_seconds, {flags} "
        "FROM calls r WHERE {edges}{agent_filter}"
    ).format(
        day=DAY_START,
        agent_col=agent_col,
        agent_raw=agent_raw,
        names=names,
        table=sql.Identifier(table),
        days=ROLLUP_DAYS,
        flags=sql.SQL(", ").join(edge_flags),
        edges=EDGE_CALLS,
        agent_filter=agent_filter,
    )


def _insights_rollup_query(where: sql.Composable, journey: bool) -> sql.Composed:
    everything = buckets.HOUR_COLUMNS + buckets.DURATION_COLUMNS + buckets.VALUE_COLUMNS
    wide = sql.SQL(
        "w AS MATERIALIZED (SELECT c.*, {outcome} AS label, {source_id} AS source_id, {source} AS source, "
        "l.timezone AS timezone FROM ({rows}) c {dims} WHERE {where})"
    ).format(
        dims=DIMENSIONS,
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
        and queries.use_rollup(cur, f, True)
        and _whole_hour_offsets(cur, f)
    )


def get_insights(f: Filters) -> dict:
    where, params = queries.filter_where(f)
    params["incl"] = f.include_pseudo
    params["follow"] = FOLLOW_UP_DAYS
    with cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cur.execute("SET LOCAL statement_timeout = '20s'")
        built_at = _journey_built(cur, params)
        journey = built_at is not None
        rollup = _use_insight_rollup(cur, f)
        key = _cache_key(cur, f, built_at, rollup)
        cached = _cached(key)
        if cached is not None:
            return cached
        if rollup:
            params.update(queries.rollup_window(f))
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
        for key_name in ("missed", "voicemail", "calls_to_book", "days_to_book", "segments"):
            result[key_name] = None
    result["estimated"] = rollup
    result["journey_status"] = "ready" if journey else "updating"
    _remember(key, result)
    return result
