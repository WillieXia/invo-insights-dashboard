import pytest


def test_volume_daily_covers_every_day(client, truth):
    days = client.get("/api/series", params={**truth["full"], "granularity": "day"}).json()
    assert len(days) == truth["days"]
    assert sum(d["calls"] for d in days) == truth["calls"]


def test_hourly_series_matches_the_breakdown(client, totals):
    hours = client.get("/api/series", params={"granularity": "hour"}).json()
    assert len(hours) >= 168
    assert sum(h["calls"] for h in hours) == totals()["calls"]


def test_hourly_is_limited_to_31_days(client, truth):
    limit = {"from": "2026-09-01", "to": "2026-10-01", "granularity": "hour"}
    ok = client.get("/api/series", params=limit)
    assert ok.status_code == 200
    assert len(ok.json()) == 31 * 24
    over = client.get("/api/series", params={**limit, "to": "2026-10-02"})
    assert over.status_code == 400
    assert "31 days" in over.json()["detail"]
    assert client.get("/api/series", params={**truth["full"], "granularity": "day"}).status_code == 200


def test_invalid_params(client):
    assert client.get("/api/series", params={"by": "office"}).status_code == 422
    assert client.get("/api/breakdown", params={"by": "day"}).status_code == 422
    assert client.get("/api/series", params={"granularity": "week"}).status_code == 422
    assert client.get("/api/series", params={"from": "garbage"}).status_code == 400


def test_series_outcomes_partition_each_bucket(client, truth):
    outcomes = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]
    for granularity in ("day", "hour"):
        points = client.get("/api/series", params={"granularity": granularity}).json()
        assert points
        assert all(sum(p[o] for o in outcomes) == p["calls"] for p in points)


def test_source_series_splits_each_bucket_by_source(client, truth):
    for granularity in ("day", "hour"):
        rows = client.get("/api/series", params={"granularity": granularity, "by": "source"}).json()
        volume = client.get("/api/series", params={"granularity": granularity}).json()
        sources = {r["key"] for r in client.get("/api/breakdown").json() if r["calls"] > 0}
        assert {r["key"] for r in rows} == sources
        assert len(rows) == len(volume) * len(sources)
        for point in volume:
            same = [r for r in rows if r["bucket"] == point["bucket"]]
            assert sum(r["calls"] for r in same) == point["calls"]
            assert sum(r["answered"] for r in same) == point["answered"]
            assert sum(r["booked"] for r in same) == point["booked"]
            assert sum(r["qualified_lead"] for r in same) == point["qualified_lead"]


def test_source_series_spend_adds_up_to_the_total(client, truth):
    params = {**truth["full"], "granularity": "day"}
    total = {p["bucket"]: p for p in client.get("/api/series", params=params).json()}
    split: dict[str, dict[str, float]] = {}
    for r in client.get("/api/series", params={**params, "by": "source"}).json():
        acc = split.setdefault(r["bucket"], {"spend": 0.0, "paid_booked": 0})
        acc["spend"] += r["spend"]
        acc["paid_booked"] += r["paid_booked"]
    for bucket, point in total.items():
        assert split[bucket]["spend"] == pytest.approx(point["spend"])
        assert split[bucket]["paid_booked"] == point["paid_booked"]


def test_breakdown_paid_metrics_match_the_series(client, truth):
    sources = client.get("/api/breakdown", params=truth["full"]).json()
    days = client.get("/api/series", params=truth["full"]).json()
    assert sum(r["paid_booked"] for r in sources) == sum(d["paid_booked"] for d in days)
    assert sum(r["paid_revenue"] for r in sources) == pytest.approx(sum(d["paid_revenue"] for d in days))
    assert all(r["channel"] is not None and r["agents"] is None for r in sources)
