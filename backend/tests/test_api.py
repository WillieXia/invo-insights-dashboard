import pytest
from fastapi.testclient import TestClient

from app.db import get_pool
from app.main import app

FULL = {"from": "2026-09-01", "to": "2026-10-30"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
    get_pool().close()


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_filters(client):
    body = client.get("/api/filters").json()
    assert "Unattributed" in body["sources"]
    assert len(body["sources"]) == 13
    assert "unknown" in body["outcomes"]


def test_summary_full_range(client):
    body = client.get("/api/summary", params=FULL).json()
    assert body["calls"] == 5000
    assert round(body["answer_rate"] * 100, 1) == 78.9
    assert float(body["revenue"]) == 432894.0
    assert body["revenue_per_call"] == 86.58


def test_outcomes_by_source_sums_to_total(client):
    rows = client.get("/api/outcomes-by-source", params=FULL).json()
    assert sum(r["total"] for r in rows) == 5000
    unattributed = next(r for r in rows if r["source"] == "Unattributed")
    assert unattributed["total"] == 144
    for r in rows:
        parts = sum(r[o] for o in ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"])
        assert parts == r["total"]


def test_default_window_is_last_seven_days(client):
    body = client.get("/api/summary").json()
    assert 0 < body["calls"] < 5000


def test_volume_day_and_hour(client):
    days = client.get("/api/volume", params={**FULL, "granularity": "day"}).json()
    assert sum(d["calls"] for d in days) == 5000
    assert len(days) == 60
    hours = client.get("/api/volume", params={"granularity": "hour"}).json()
    assert len(hours) >= 168
    assert sum(h["calls"] for h in hours) == client.get("/api/summary").json()["calls"]


def test_source_and_outcome_filters(client):
    rows = client.get("/api/calls", params={**FULL, "source": "Search - Core Services", "outcome": "booked", "limit": 200}).json()
    assert rows
    assert all(r["source"] == "Search - Core Services" and r["outcome"] == "booked" for r in rows)


def test_calls_feed_order_and_limit(client):
    rows = client.get("/api/calls", params={"limit": 10}).json()
    assert len(rows) == 10
    times = [r["started_at"] for r in rows]
    assert times == sorted(times, reverse=True)


def test_invalid_params(client):
    assert client.get("/api/summary", params={"outcome": "nope"}).status_code == 400
    assert client.get("/api/summary", params={"from": "garbage"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2026-10-30", "to": "2026-09-01"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2020-01-01", "to": "2026-10-30"}).status_code == 400
    assert client.get("/api/calls", params={"limit": 0}).status_code == 422
    assert client.get("/api/volume", params={"granularity": "week"}).status_code == 422


def test_sql_injection_is_inert(client):
    r = client.get("/api/summary", params={**FULL, "source": "x'; DROP TABLE calls; --"})
    assert r.status_code == 200
    assert r.json()["calls"] == 0
    assert client.get("/api/summary", params=FULL).json()["calls"] == 5000


def test_dashboard_role_is_read_only(client):
    from app.db import cursor
    import psycopg

    with pytest.raises(psycopg.Error):
        with cursor() as cur:
            cur.execute("DELETE FROM calls")
    with pytest.raises(psycopg.Error):
        with cursor() as cur:
            cur.execute("SELECT count(*) FROM raw.calls")
