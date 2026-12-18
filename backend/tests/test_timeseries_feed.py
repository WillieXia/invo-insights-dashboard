def test_volume_daily_covers_every_day(client, truth):
    days = client.get("/api/volume", params={**truth["full"], "granularity": "day"}).json()
    assert len(days) == truth["days"]
    assert sum(d["calls"] for d in days) == truth["calls"]


def test_volume_hourly_matches_source_totals(client, totals):
    hours = client.get("/api/volume", params={"granularity": "hour"}).json()
    assert len(hours) >= 168
    assert sum(h["calls"] for h in hours) == totals()["calls"]


def test_hourly_is_limited_to_31_days(client, truth):
    limit = {"from": "2026-09-01", "to": "2026-10-01", "granularity": "hour"}
    ok = client.get("/api/volume", params=limit)
    assert ok.status_code == 200
    assert len(ok.json()) == 31 * 24
    over = client.get("/api/volume", params={**limit, "to": "2026-10-02"})
    assert over.status_code == 400
    assert "31 days" in over.json()["detail"]
    assert client.get("/api/volume", params={**truth["full"], "granularity": "day"}).status_code == 200


def test_invalid_params(client):
    assert client.get("/api/volume", params={"granularity": "week"}).status_code == 422
    assert client.get("/api/volume", params={"from": "garbage"}).status_code == 400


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
