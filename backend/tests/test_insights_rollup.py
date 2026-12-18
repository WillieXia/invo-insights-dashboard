import math
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import sql

from app import buckets, queries
from app.db import cursor, one
from app.filters import Filters

FILTERS = [
    {"include_pseudo": False},
    {"include_pseudo": True},
    {"include_pseudo": True, "sources": ("cmp_01", "pseudo_cmp_01", "unattributed")},
    {"include_pseudo": True, "locations": ("loc_01", "loc_03")},
    {"include_pseudo": False, "sources": ("cmp_01",), "locations": ("loc_01",)},
    {"include_pseudo": True, "outcomes": ("booked", "missed")},
    {"include_pseudo": True, "outcomes": ("unknown",)},
]
EXACT = (
    "duration_bands",
    "sources",
    "heatmap",
    "value_bins",
    "missed",
    "voicemail",
    "calls_to_book",
    "days_to_book",
    "segments",
)


@pytest.fixture(scope="module")
def windows(client):
    with cursor() as cur:
        cur.execute(
            "SELECT min(started_at) FILTER (WHERE NOT is_pseudo) AS real_start, "
            "max(started_at) FILTER (WHERE NOT is_pseudo) AS real_end FROM calls"
        )
        t = one(cur)
    start = t["real_start"].replace(minute=17, second=3)
    return [
        (start, start + timedelta(days=3, hours=5)),
        (start - timedelta(days=40), start + timedelta(days=12)),
        (t["real_end"] - timedelta(days=45, hours=7), t["real_end"] + timedelta(seconds=1)),
        (datetime(2026, 10, 10, 5, tzinfo=UTC), datetime(2026, 10, 10, 20, tzinfo=UTC)),
    ]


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


def _close(estimate: float, exact: float, edges: tuple[int, ...]):
    slack = buckets.width_at(edges, exact) + buckets.width_at(edges, estimate)
    if math.isinf(slack):
        assert min(estimate, exact) >= edges[-3]
        return
    assert abs(estimate - exact) <= slack


def _both(monkeypatch, f: Filters) -> tuple[dict, dict]:
    with monkeypatch.context() as m:
        m.setattr(queries, "ROLLUP_INSIGHT_DAYS", 0)
        m.setattr(queries, "_use_rollup", lambda cur, f, wanted: wanted)
        rolled = queries.get_insights(f)
    with monkeypatch.context() as m:
        m.setattr(queries, "_use_insight_rollup", lambda cur, f: False)
        exact = queries.get_insights(f)
    return rolled, exact


@pytest.mark.parametrize("extra", FILTERS, ids=str)
def test_rollup_insights_match_the_exact_path(monkeypatch, client, windows, extra):
    for start, end in windows:
        f = Filters(
            start=start,
            end=end,
            include_pseudo=extra["include_pseudo"],
            sources=extra.get("sources", ()),
            locations=extra.get("locations", ()),
            outcomes=extra.get("outcomes", ()),
        )
        rolled, exact = _both(monkeypatch, f)
        assert rolled["estimated"] is True and exact["estimated"] is False
        for section in EXACT:
            _same(rolled[section], exact[section])
        assert rolled["value_stats"]["bookings"] == exact["value_stats"]["bookings"]
        assert rolled["value_stats"]["mean"] == pytest.approx(exact["value_stats"]["mean"])
        _close(rolled["value_stats"]["median"], exact["value_stats"]["median"], buckets.VALUE_EDGES)
        assert [d["outcome"] for d in rolled["duration"]] == [d["outcome"] for d in exact["duration"]]
        for r, e in zip(rolled["duration"], exact["duration"], strict=True):
            assert r["calls"] == e["calls"]
            assert r["mean"] == pytest.approx(e["mean"])
            for p in queries.PERCENTILES:
                _close(r[p], e[p], buckets.DURATION_EDGES)
        assert [a["agent_id"] for a in rolled["agents"]] == [a["agent_id"] for a in exact["agents"]]
        for r, e in zip(rolled["agents"], exact["agents"], strict=True):
            assert (r["calls"], r["booked"]) == (e["calls"], e["booked"])
            assert r["revenue"] == pytest.approx(e["revenue"])
            assert r["expected_booked"] == pytest.approx(e["expected_booked"])
            _close(r["median_duration"], e["median_duration"], buckets.DURATION_EDGES)


def test_long_ranges_read_the_rollup_and_short_ranges_do_not(monkeypatch, client, windows):
    used: list[bool] = []
    real = queries._use_insight_rollup

    def spy(cur, f):
        result = real(cur, f)
        used.append(result)
        return result

    monkeypatch.setattr(queries, "_use_rollup", lambda cur, f, wanted: wanted)
    monkeypatch.setattr(queries, "_use_insight_rollup", spy)
    short, long = windows[0], windows[1]
    queries.get_insights(Filters(start=short[0], end=short[1], sources=(), outcomes=()))
    queries.get_insights(Filters(start=long[0], end=long[1], sources=(), outcomes=()))
    assert used == [False, True]


def test_unhealthy_rollup_keeps_long_ranges_exact(monkeypatch, client, windows):
    monkeypatch.setattr(queries, "_use_rollup", lambda cur, f, wanted: False)
    start, end = windows[1]
    assert queries.get_insights(Filters(start=start, end=end, sources=(), outcomes=()))["estimated"] is False


def test_estimates_interpolate_inside_the_bucket():
    counts = [0] * len(buckets.DURATION_EDGES)
    counts[buckets.duration_bucket(70)] = 4
    assert buckets.estimate(buckets.DURATION_EDGES, counts, 0.5) == pytest.approx(67.5)
    counts = [0] * len(buckets.DURATION_EDGES)
    counts[-1] = 3
    assert buckets.estimate(buckets.DURATION_EDGES, counts, 0.9) == buckets.DURATION_EDGES[-1]
    assert buckets.estimate(buckets.DURATION_EDGES, [0] * len(counts), 0.5) == 0.0


@pytest.mark.parametrize(
    "zone,ok",
    [("America/New_York", True), ("Asia/Kolkata", False), ("America/St_Johns", False), ("Australia/Lord_Howe", False)],
)
def test_offices_off_the_whole_hour_keep_insights_exact(client, zone, ok):
    f = Filters(start=datetime(2026, 1, 1, tzinfo=UTC), end=datetime(2026, 7, 1, tzinfo=UTC), sources=(), outcomes=())
    zones = sql.SQL("SELECT %(zone)s::text AS timezone UNION ALL SELECT 'America/Chicago'")
    with cursor() as cur:
        assert queries._whole_hour_offsets(cur, f, zones, {"zone": zone}) is ok
