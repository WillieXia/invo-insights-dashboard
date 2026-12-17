from datetime import UTC, datetime

import pytest

from app import queries
from app.filters import Filters

RANGES = [
    ("2026-08-30T00:00:00", "2026-09-03T00:00:00"),
    ("2026-08-29T07:13:00", "2026-09-02T18:41:09"),
    ("2026-10-10T05:00:00", "2026-10-10T20:00:00"),
    ("2026-10-12T00:00:00", "2026-10-13T00:00:00"),
    ("2026-07-03T11:00:00", "2026-07-09T23:59:59"),
]
FILTERS = [
    {"include_pseudo": False},
    {"include_pseudo": True},
    {"include_pseudo": True, "outcomes": ("booked", "missed")},
    {"include_pseudo": True, "outcomes": ("unknown",)},
]


def _filters(start: str, end: str, extra: dict) -> Filters:
    return Filters(
        start=datetime.fromisoformat(start).replace(tzinfo=UTC),
        end=datetime.fromisoformat(end).replace(tzinfo=UTC),
        include_pseudo=extra.get("include_pseudo", False),
        sources=extra.get("sources", ()),
        locations=extra.get("locations", ()),
        outcomes=extra.get("outcomes", ()),
    )


def _raw(monkeypatch):
    monkeypatch.setattr(queries, "_scope", lambda f, rollup=True: _orig(f, False))


_orig = queries._scope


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


def _both(monkeypatch, fn, *args):
    fast = fn(*args)
    _raw(monkeypatch)
    slow = fn(*args)
    monkeypatch.setattr(queries, "_scope", _orig)
    return fast, slow


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_summary_matches_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    fast, slow = _both(monkeypatch, queries.get_summary, f)
    _same(fast, slow)


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_sources_and_offices_match_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    for fn in (queries.get_outcomes_by_source, queries.get_offices):
        fast, slow = _both(monkeypatch, fn, f)
        _same(fast, slow)


@pytest.mark.parametrize("start,end", RANGES[:2] + RANGES[4:])
@pytest.mark.parametrize("extra", FILTERS[:2])
def test_daily_series_match_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    for fn in (queries.get_volume, queries.get_history, queries.get_source_history):
        fast, slow = _both(monkeypatch, fn, f, "day")
        _same(fast, slow)
