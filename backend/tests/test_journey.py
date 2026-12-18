from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import LiteralString, cast

import pytest
from psycopg import sql

from app import queries
from app.db import cursor, one
from app.filters import Filters

FILTERS = [
    {"include_pseudo": False},
    {"include_pseudo": True},
    {"include_pseudo": True, "sources": ("cmp_01", "pseudo_cmp_01", "unattributed")},
    {"include_pseudo": True, "locations": ("loc_01", "loc_03")},
    {"include_pseudo": False, "sources": ("cmp_01",), "locations": ("loc_01",)},
    {"include_pseudo": True, "outcomes": ("booked", "qualified_lead", "missed", "voicemail")},
]


@pytest.fixture(scope="module")
def windows(client):
    with cursor() as cur:
        cur.execute(
            "SELECT min(started_at) FILTER (WHERE NOT is_pseudo) AS real_start, "
            "max(started_at) FILTER (WHERE NOT is_pseudo) AS real_end, "
            "max(started_at) FILTER (WHERE is_pseudo) AS pseudo_end FROM calls"
        )
        t = one(cur)
    found = [
        (t["real_start"], t["real_end"] + timedelta(seconds=1), True),
        (t["real_start"], t["real_start"] + timedelta(days=4), False),
        (t["real_end"] - timedelta(days=4), t["real_end"] + timedelta(seconds=1), False),
    ]
    if t["pseudo_end"] is not None:
        found.append((t["pseudo_end"] - timedelta(days=2), t["real_start"] + timedelta(days=2), False))
    return found


def _same(a, b):
    if isinstance(a, list):
        assert len(a) == len(b)
        for x, y in zip(a, b, strict=True):
            _same(x, y)
    elif isinstance(a, dict):
        assert a.keys() == b.keys()
        for k in a:
            _same(a[k], b[k])
    elif isinstance(a, float):
        assert a == pytest.approx(b)
    else:
        assert a == b


def _ready() -> bool:
    with cursor() as cur:
        return queries._journey_ready(cur, {"follow": queries.FOLLOW_UP_DAYS})


def test_journey_table_is_fresh_after_a_load(client):
    assert _ready()


def test_journey_table_covers_every_call_in_both_scopes(client):
    with cursor() as cur:
        cur.execute(
            "SELECT (SELECT count(*) FROM calls) AS calls, "
            "(SELECT count(*) FROM calls WHERE NOT is_pseudo) AS real_calls, "
            "(SELECT count(*) FROM call_journey WHERE include_pseudo) AS with_pseudo, "
            "(SELECT count(*) FROM call_journey WHERE NOT include_pseudo) AS without_pseudo"
        )
        t = one(cur)
    assert t["with_pseudo"] == t["calls"]
    assert t["without_pseudo"] == t["real_calls"]


def test_writes_to_calls_mark_the_journey_table_stale(client):
    with cursor() as cur:
        cur.execute(
            "SELECT array_agg(t.tgname ORDER BY t.tgname) AS names FROM pg_trigger t "
            "JOIN pg_proc p ON p.oid = t.tgfoid WHERE t.tgrelid = 'public.calls'::regclass "
            "AND p.proname = 'call_journey_stale'"
        )
        names = one(cur)["names"]
    assert names == ["call_journey_stale", "call_journey_stale_on_truncate"]


def test_a_different_follow_up_window_is_not_ready(monkeypatch, client):
    monkeypatch.setattr(queries, "FOLLOW_UP_DAYS", queries.FOLLOW_UP_DAYS + 1)
    assert not _ready()


LATEST = "(SELECT max(started_at) FROM calls WHERE (%(incl)s OR NOT is_pseudo))"
WINDOW = f"f.started_at <= {LATEST} - make_interval(days => %(follow)s)"


def _followup(outcome: str) -> str:
    return (
        "SELECT row_to_json(x) FROM (SELECT count(*) AS total, count(*) FILTER (WHERE back24) AS callback_24h, "
        "count(*) FILTER (WHERE back7) AS callback_7d, count(*) FILTER (WHERE booked7) AS booked_7d FROM ("
        "SELECT f.call_id, bool_or(n.started_at <= f.started_at + interval '24 hours') AS back24, "
        "bool_or(n.call_id IS NOT NULL) AS back7, bool_or(n.outcome = 'booked') AS booked7 "
        "FROM f LEFT JOIN calls n ON n.caller_number_hash = f.caller_number_hash "
        "AND n.started_at > f.started_at AND n.started_at <= f.started_at + make_interval(days => %(follow)s) "
        "AND (%(incl)s OR NOT n.is_pseudo) "
        f"WHERE f.outcome = '{outcome}' AND {WINDOW} GROUP BY f.call_id) t) x"
    )


REFERENCE = f"""
WITH f AS MATERIALIZED ({{filtered}})
SELECT
  (SELECT COALESCE(json_object_agg(source_id, n), '{{{{}}}}'::json) FROM (
     SELECT source_id, count(*) AS n FROM (
       SELECT DISTINCT ON (COALESCE(f.caller_number_hash, f.call_id)) f.source_id FROM f
       WHERE f.outcome = 'qualified_lead' AND NOT EXISTS (
         SELECT 1 FROM calls b WHERE b.caller_number_hash = f.caller_number_hash AND b.outcome = 'booked'
         AND b.started_at >= f.started_at AND (%(incl)s OR NOT b.is_pseudo))
       ORDER BY COALESCE(f.caller_number_hash, f.call_id), f.started_at DESC, f.call_id) o GROUP BY 1) s) AS open_leads,
  ({_followup("missed")}) AS missed,
  ({_followup("voicemail")}) AS voicemail,
  (SELECT COALESCE(json_agg(x ORDER BY x.calls_to_book, x.days_to_book), '[]'::json) FROM (
     SELECT count(a.call_id) FILTER (WHERE a.started_at <= b.started_at) AS calls_to_book,
            floor(extract(epoch FROM b.started_at - min(a.started_at)) / 86400)::int AS days_to_book
     FROM (SELECT f.caller_number_hash, f.started_at FROM f JOIN (
             SELECT DISTINCT ON (c.caller_number_hash) c.call_id FROM calls c
             WHERE c.outcome = 'booked' AND (%(incl)s OR NOT c.is_pseudo)
             ORDER BY c.caller_number_hash, c.started_at, c.call_id) fb ON fb.call_id = f.call_id) b
     JOIN calls a ON a.caller_number_hash = b.caller_number_hash AND (%(incl)s OR NOT a.is_pseudo)
     GROUP BY b.caller_number_hash, b.started_at) x) AS journeys,
  (SELECT COALESCE(json_agg(x ORDER BY x.is_returning), '[]'::json) FROM (
     SELECT is_returning, count(*) AS calls, count(*) FILTER (WHERE outcome = 'booked') AS booked,
            COALESCE(sum(revenue_usd), 0)::float8 AS revenue
     FROM (SELECT f.*, EXISTS (SELECT 1 FROM calls a WHERE a.caller_number_hash = f.caller_number_hash
                               AND a.started_at < f.started_at AND (%(incl)s OR NOT a.is_pseudo)) AS is_returning
           FROM f WHERE f.answered) t GROUP BY 1) x) AS segments
"""


def _days(d: int) -> int:
    return d if d <= 7 else 8 if d <= 14 else 9 if d <= 30 else 10


def _reference(f: Filters) -> dict:
    where, params = queries._where(f)
    params.update(incl=f.include_pseudo, follow=queries.FOLLOW_UP_DAYS)
    filtered = queries.FILTERED.format(
        outcome=queries.OUTCOME_EXPR,
        source_id=queries.SOURCE_ID_EXPR,
        source=queries.SOURCE_EXPR,
        base=queries.BASE,
        where=where,
    )
    with cursor() as cur:
        cur.execute(sql.SQL(cast(LiteralString, REFERENCE)).format(filtered=filtered), params)
        row = one(cur)
    calls: Counter[int] = Counter()
    days: Counter[int] = Counter()
    for j in row["journeys"]:
        calls[min(j["calls_to_book"], 5)] += 1
        days[_days(j["days_to_book"])] += 1
    return {
        "open_leads": row["open_leads"],
        "missed": row["missed"],
        "voicemail": row["voicemail"],
        "calls_to_book": [{"key": k, "count": v} for k, v in sorted(calls.items())],
        "days_to_book": [{"key": k, "count": v} for k, v in sorted(days.items())],
        "segments": row["segments"],
    }


@pytest.mark.parametrize("extra", FILTERS, ids=str)
def test_journey_table_matches_a_live_reference(client, windows, extra):
    assert _ready()
    for start, end, full in windows:
        if full and extra["include_pseudo"]:
            continue
        f = Filters(
            start=start,
            end=end,
            include_pseudo=extra["include_pseudo"],
            sources=extra.get("sources", ()),
            locations=extra.get("locations", ()),
            outcomes=extra.get("outcomes", ()),
        )
        got = queries.get_insights(f)
        want = _reference(f)
        assert got["journey_status"] == "ready"
        open_leads = {s["source_id"]: s["open_leads"] for s in got["sources"] if s["open_leads"]}
        assert open_leads == want.pop("open_leads")
        for section, expected in want.items():
            _same(got[section], expected)


def test_stale_journey_table_reports_updating(monkeypatch, client, windows):
    start, end, _ = windows[1]
    monkeypatch.setattr(queries, "_journey_ready", lambda cur, params: False)
    got = queries.get_insights(Filters(start=start, end=end, sources=(), outcomes=()))
    assert got["journey_status"] == "updating"
    for section in ("missed", "voicemail", "calls_to_book", "days_to_book", "segments"):
        assert got[section] is None
    assert got["sources"] and all(s["open_leads"] is None for s in got["sources"])
    assert got["duration"] and got["heatmap"]


def test_insights_never_join_calls_for_journey_sections(client):
    f = Filters(start=datetime(2026, 1, 1, tzinfo=UTC), end=datetime(2026, 2, 1, tzinfo=UTC), sources=(), outcomes=())
    where, _ = queries._where(f)
    with cursor() as cur:
        for section in queries._journey_sections(where).values():
            text = section.as_string(cur.connection)
            assert "FROM call_journey c" in text
            assert "JOIN calls" not in text


@pytest.mark.parametrize("table", ("call_journey", "call_journey_state"))
def test_only_the_pipeline_can_rebuild_the_journey_table(client, table):
    with cursor() as cur:
        cur.execute(
            "SELECT bool_and(has_table_privilege('pipeline_role', %(t)s, p)) AS pipeline, "
            "has_table_privilege('pipeline_role', %(t)s, 'UPDATE') AS pipeline_update, "
            "has_table_privilege('dashboard_role', %(t)s, 'SELECT') AS dashboard_read, "
            "bool_or(has_table_privilege('dashboard_role', %(t)s, p)) AS dashboard_write "
            "FROM unnest(ARRAY['INSERT', 'DELETE', 'TRUNCATE']) p",
            {"t": f"public.{table}"},
        )
        t = one(cur)
    assert t["pipeline"] and t["dashboard_read"]
    assert not t["pipeline_update"] and not t["dashboard_write"]
