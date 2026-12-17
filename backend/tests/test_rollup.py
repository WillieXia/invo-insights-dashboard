from datetime import UTC, date, datetime

import psycopg
import pytest

from app import queries
from app.db import cursor, one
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
    {"include_pseudo": True, "sources": ("cmp_01", "pseudo_cmp_01", "unattributed")},
    {"include_pseudo": True, "locations": ("loc_01", "loc_03")},
    {"include_pseudo": False, "sources": ("cmp_01",), "locations": ("loc_01",)},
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


_orig = queries._scope


def _unrolled(monkeypatch):
    monkeypatch.setattr(queries, "_scope", lambda f, rollup=True: _orig(f, False))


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
    _unrolled(monkeypatch)
    slow = fn(*args)
    monkeypatch.setattr(queries, "_scope", _orig)
    return fast, slow


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_summary_matches_unrolled(monkeypatch, client, start, end, extra):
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


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS[:5])
def test_daily_series_match_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    for fn in (queries.get_volume, queries.get_history, queries.get_source_history):
        fast, slow = _both(monkeypatch, fn, f, "day")
        _same(fast, slow)


def test_rollup_totals_equal_calls_totals(client):
    with cursor() as cur:
        cur.execute(
            """
            SELECT p.is_pseudo,
                   (SELECT count(*) FROM calls c WHERE c.is_pseudo = p.is_pseudo) AS calls,
                   (SELECT COALESCE(sum(d.calls), 0) FROM calls_daily d WHERE d.is_pseudo = p.is_pseudo) AS rolled,
                   (SELECT COALESCE(sum(c.revenue_usd), 0) FROM calls c WHERE c.is_pseudo = p.is_pseudo) AS revenue,
                   (SELECT COALESCE(sum(d.revenue), 0) FROM calls_daily d
                    WHERE d.is_pseudo = p.is_pseudo) AS rolled_rev
            FROM (VALUES (false), (true)) p(is_pseudo)
            """
        )
        rows = cur.fetchall()
    for r in rows:
        assert r["calls"] == r["rolled"]
        assert r["revenue"] == r["rolled_rev"]


def test_rollup_status_is_reported_on_diagnostics(client):
    body = client.get("/api/diagnostics").json()
    assert body["rollup"]["ok"] is True
    assert "rollup" in body["rollup"]["message"].lower()


class _Cursor:
    def __init__(self, rows=None, error=None):
        self.rows = rows
        self.error = error

    def execute(self, *_):
        if self.error:
            raise self.error

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _status(monkeypatch, rows=None, error=None):
    monkeypatch.setattr(queries, "cursor", lambda: _Cursor(rows, error))
    return queries.get_rollup_status()


def test_rollup_status_flags_a_missing_pseudo_rollup(monkeypatch):
    status = _status(
        monkeypatch,
        rows=[
            {"is_pseudo": False, "calls_day": date(2026, 10, 30), "rollup_day": date(2026, 10, 30)},
            {"is_pseudo": True, "calls_day": date(2026, 8, 31), "rollup_day": None},
        ],
    )
    assert status["ok"] is False
    assert "no pseudo rows" in status["message"]


def test_rollup_status_flags_a_stale_rollup(monkeypatch):
    status = _status(
        monkeypatch,
        rows=[
            {"is_pseudo": False, "calls_day": date(2026, 10, 30), "rollup_day": date(2026, 10, 1)},
            {"is_pseudo": True, "calls_day": None, "rollup_day": None},
        ],
    )
    assert status["ok"] is False
    assert "2026-10-01" in status["message"]


def test_rollup_status_reports_database_errors_instead_of_failing(monkeypatch):
    status = _status(monkeypatch, error=psycopg.errors.InsufficientPrivilege("permission denied"))
    assert status["ok"] is False
    assert "Could not check" in status["message"]


def test_rollup_status_flags_a_missing_table(monkeypatch):
    status = _status(monkeypatch, error=psycopg.errors.UndefinedTable("no calls_daily"))
    assert status["ok"] is False
    assert "does not exist" in status["message"]


def test_sessions_bucket_days_in_utc(client):
    with cursor() as cur:
        cur.execute("SHOW timezone")
        assert one(cur)["TimeZone"] == "UTC"
