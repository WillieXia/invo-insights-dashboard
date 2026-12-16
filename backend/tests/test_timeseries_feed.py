FULL = {"from": "2026-09-01", "to": "2026-10-30"}


def test_volume_daily_covers_every_day(client):
    days = client.get("/api/volume", params={**FULL, "granularity": "day"}).json()
    assert len(days) == 60
    assert sum(d["calls"] for d in days) == 5000


def test_volume_hourly_matches_summary(client):
    hours = client.get("/api/volume", params={"granularity": "hour"}).json()
    assert len(hours) >= 168
    assert sum(h["calls"] for h in hours) == client.get("/api/summary").json()["calls"]


def test_calls_feed_filters(client):
    params = {**FULL, "source": "Search - Core Services", "outcome": "booked", "limit": 200}
    rows = client.get("/api/calls", params=params).json()
    assert rows
    assert all(r["source"] == "Search - Core Services" and r["outcome"] == "booked" for r in rows)


def test_calls_feed_is_newest_first_and_limited(client):
    rows = client.get("/api/calls", params={"limit": 10}).json()
    assert len(rows) == 10
    times = [r["started_at"] for r in rows]
    assert times == sorted(times, reverse=True)


def test_calls_feed_cursor_pages_backwards(client):
    first = client.get("/api/calls", params={"limit": 5}).json()
    second = client.get("/api/calls", params={"limit": 5, "before": first[-1]["started_at"]}).json()
    assert second
    assert all(r["started_at"] < first[-1]["started_at"] for r in second)


def test_invalid_params(client):
    assert client.get("/api/calls", params={"limit": 0}).status_code == 422
    assert client.get("/api/volume", params={"granularity": "week"}).status_code == 422
    assert client.get("/api/calls", params={"from": "garbage"}).status_code == 400
