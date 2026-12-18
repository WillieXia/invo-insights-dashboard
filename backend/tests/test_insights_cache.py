from datetime import UTC, datetime, timedelta

import pytest

from app import insights, reconcile
from app.db import cursor, one
from app.filters import Filters


@pytest.fixture(scope="module")
def ranges(client):
    with cursor() as cur:
        cur.execute("SELECT max(started_at) FILTER (WHERE NOT is_pseudo) AS real_end FROM calls")
        end = one(cur)["real_end"] + timedelta(seconds=1)
    return [
        Filters(start=end - timedelta(days=days), end=end, sources=(), outcomes=(), include_pseudo=True)
        for days in (3, 7, 45)
    ]


def _block_queries(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("query ran on a cache hit")

    monkeypatch.setattr(insights, "_insights_query", fail)
    monkeypatch.setattr(insights, "_insights_rollup_query", fail)


def test_repeat_request_is_served_from_the_cache(ranges, monkeypatch):
    first = insights.get_insights(ranges[0])
    assert first["journey_status"] == "ready"
    _block_queries(monkeypatch)
    assert insights.get_insights(ranges[0]) == first


def test_callers_cannot_change_the_cached_response(ranges):
    first = insights.get_insights(ranges[0])
    first["sources"].clear()
    assert insights.get_insights(ranges[0])["sources"]


def test_a_rebuilt_journey_table_invalidates_the_cache(ranges, monkeypatch):
    insights.get_insights(ranges[0])
    rebuilt = datetime.now(UTC) + timedelta(days=1)
    monkeypatch.setattr(insights, "_journey_built", lambda cur, params: rebuilt)
    calls = []
    real = insights._insights_query

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(insights, "_insights_query", counting)
    insights.get_insights(ranges[0])
    assert calls == [1]


def _count_queries(monkeypatch) -> list[int]:
    calls: list[int] = []
    real = insights._insights_query

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(insights, "_insights_query", counting)
    return calls


def test_a_new_data_version_invalidates_the_cache(ranges, monkeypatch):
    insights.get_insights(ranges[0])
    stored = insights.calls_meta.stored
    monkeypatch.setattr(insights.calls_meta, "stored", lambda cur: {**stored(cur), "version": -1})
    calls = _count_queries(monkeypatch)
    insights.get_insights(ranges[0])
    insights.get_insights(ranges[0])
    assert calls == [1]


def test_key_and_query_read_one_snapshot(ranges, monkeypatch):
    seen = []
    real = insights._journey_built

    def built(cur, params):
        cur.execute("SHOW transaction_isolation")
        seen.append(one(cur)["transaction_isolation"])
        return real(cur, params)

    monkeypatch.setattr(insights, "_journey_built", built)
    insights.get_insights(ranges[0])
    assert seen == ["repeatable read"]


def test_stale_journey_responses_are_not_cached(ranges, monkeypatch):
    monkeypatch.setattr(insights, "_journey_built", lambda cur, params: None)
    assert insights.get_insights(ranges[0])["journey_status"] == "updating"
    assert not insights._cache


def test_untrusted_data_version_is_not_cached(ranges, monkeypatch):
    monkeypatch.setattr(reconcile, "meta_is_trusted", lambda now=None: False)
    insights.get_insights(ranges[0])
    assert not insights._cache


def test_cache_keeps_only_the_most_recent_entries(ranges, monkeypatch):
    monkeypatch.setattr(insights, "CACHE_SIZE", 2)
    for f in ranges:
        insights.get_insights(f)
    assert len(insights._cache) == 2
    assert [key[0] for key in insights._cache] == ranges[1:]


def test_entries_expire_even_if_no_write_was_seen(ranges, monkeypatch):
    insights.get_insights(ranges[0])
    clock = insights.time.monotonic() + insights.CACHE_SECONDS + 1
    monkeypatch.setattr(insights.time, "monotonic", lambda: clock)
    calls = []
    real = insights._insights_query

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(insights, "_insights_query", counting)
    insights.get_insights(ranges[0])
    assert calls == [1]
