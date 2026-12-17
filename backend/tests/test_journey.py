from datetime import timedelta

import pytest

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
JOURNEY_SECTIONS = ("sources", "missed", "voicemail", "calls_to_book", "days_to_book", "segments")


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


def test_stale_journey_table_falls_back(monkeypatch, client):
    monkeypatch.setattr(queries, "FOLLOW_UP_DAYS", queries.FOLLOW_UP_DAYS + 1)
    assert not _ready()


@pytest.mark.parametrize("extra", FILTERS, ids=str)
def test_journey_table_matches_the_live_queries(monkeypatch, client, windows, extra):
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
        fast = queries.get_insights(f)
        with monkeypatch.context() as m:
            m.setattr(queries, "_journey_ready", lambda cur, params: False)
            slow = queries.get_insights(f)
        for section in JOURNEY_SECTIONS:
            _same(fast[section], slow[section])
        _same(fast, slow)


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
