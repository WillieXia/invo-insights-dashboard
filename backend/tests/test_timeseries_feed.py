import pytest

from app.db import cursor


def test_volume_daily_covers_every_day(client, truth):
    days = client.get("/api/volume", params={**truth["full"], "granularity": "day"}).json()
    assert len(days) == truth["days"]
    assert sum(d["calls"] for d in days) == truth["calls"]


def test_volume_hourly_matches_summary(client):
    hours = client.get("/api/volume", params={"granularity": "hour"}).json()
    assert len(hours) >= 168
    assert sum(h["calls"] for h in hours) == client.get("/api/summary").json()["calls"]


def test_hourly_is_limited_to_31_days(client, truth):
    limit = {"from": "2026-09-01", "to": "2026-10-01", "granularity": "hour"}
    ok = client.get("/api/volume", params=limit)
    assert ok.status_code == 200
    assert len(ok.json()) == 31 * 24
    over = client.get("/api/volume", params={**limit, "to": "2026-10-02"})
    assert over.status_code == 400
    assert "31 days" in over.json()["detail"]
    assert client.get("/api/volume", params={**truth["full"], "granularity": "day"}).status_code == 200


def test_calls_feed_filters(client, truth):
    campaign = truth["campaign"]
    params = {**truth["full"], "source": campaign["id"], "outcome": "booked", "limit": 200}
    rows = client.get("/api/calls", params=params).json()
    assert rows
    assert all(
        r["source_id"] == campaign["id"] and r["source"] == campaign["name"] and r["outcome"] == "booked" for r in rows
    )


def test_calls_feed_is_newest_first_and_limited(client):
    rows = client.get("/api/calls", params={"limit": 10}).json()
    assert len(rows) == 10
    times = [r["started_at"] for r in rows]
    assert times == sorted(times, reverse=True)


def test_calls_feed_cursor_pages_backwards(client):
    first = client.get("/api/calls", params={"limit": 5}).json()
    last = first[-1]
    second = client.get(
        "/api/calls", params={"limit": 5, "before": last["started_at"], "before_id": last["call_id"]}
    ).json()
    assert second
    assert all((r["started_at"], r["call_id"]) < (last["started_at"], last["call_id"]) for r in second)


def test_calls_feed_cursor_keeps_calls_that_share_a_timestamp(client, truth):
    with cursor() as cur:
        cur.execute(
            "SELECT started_at, array_agg(call_id ORDER BY call_id DESC) AS ids "
            "FROM calls WHERE NOT is_pseudo GROUP BY started_at HAVING count(*) > 1 ORDER BY started_at DESC LIMIT 1"
        )
        tie = cur.fetchone()
    if tie is None:
        pytest.skip("no calls share a timestamp in this dataset")
    first_id, second_id = tie["ids"][0], tie["ids"][1]
    page = client.get(
        "/api/calls",
        params={**truth["full"], "limit": 1, "before": tie["started_at"].isoformat(), "before_id": first_id},
    ).json()
    assert page[0]["call_id"] == second_id


def test_calls_feed_pages_through_every_call_exactly_once(client, truth):
    seen = []
    cursor = {}
    while True:
        page = client.get("/api/calls", params={**truth["full"], "limit": 200, **cursor}).json()
        if not page:
            break
        seen += [r["call_id"] for r in page]
        cursor = {"before": page[-1]["started_at"], "before_id": page[-1]["call_id"]}
    assert len(seen) == len(set(seen)) == truth["calls"]


def test_invalid_params(client):
    assert client.get("/api/calls", params={"limit": 0}).status_code == 422
    assert client.get("/api/volume", params={"granularity": "week"}).status_code == 422
    assert client.get("/api/calls", params={"from": "garbage"}).status_code == 400


def test_volume_outcomes_partition_each_bucket(client, truth):
    outcomes = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]
    for granularity in ("day", "hour"):
        points = client.get("/api/volume", params={"granularity": granularity}).json()
        assert points
        assert all(sum(p[o] for o in outcomes) == p["calls"] for p in points)


def test_source_history_splits_each_bucket_by_source(client, truth):
    for granularity in ("day", "hour"):
        rows = client.get("/api/source-history", params={"granularity": granularity}).json()
        volume = client.get("/api/volume", params={"granularity": granularity}).json()
        sources = {r["source_id"] for r in client.get("/api/outcomes-by-source").json() if r["total"] > 0}
        assert {r["source_id"] for r in rows} == sources
        assert len(rows) == len(volume) * len(sources)
        for point in volume:
            same = [r for r in rows if r["bucket"] == point["bucket"]]
            assert sum(r["calls"] for r in same) == point["calls"]
            assert sum(r["answered"] for r in same) == point["answered"]
            assert sum(r["booked"] for r in same) == point["booked"]
            assert sum(r["qualified_leads"] for r in same) == point["qualified_lead"]
