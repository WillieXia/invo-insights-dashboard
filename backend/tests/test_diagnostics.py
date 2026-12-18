import logging

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from app import db, diagnostics, queries
from app.main import app


@pytest.fixture(autouse=True)
def clean_store(monkeypatch):
    diagnostics.reset()
    monkeypatch.setattr(db, "RETRY_DELAY_SECONDS", 0)
    yield
    diagnostics.reset()


class FlakyPool:
    def __init__(self, real, failures):
        self.real = real
        self.failures = failures

    def connection(self, *args, **kwargs):
        if self.failures:
            self.failures -= 1
            raise PoolTimeout("no connection available")
        return self.real.connection(*args, **kwargs)


def flaky(monkeypatch, failures):
    real = db.get_pool()
    pool = FlakyPool(real, failures)
    monkeypatch.setattr(db, "get_pool", lambda: pool)


def report(client):
    return client.get("/api/diagnostics").json()


def test_health_reports_the_database(client):
    body = client.get("/api/health").json()
    assert body == {"status": "ok", "database": "ok", "latency_ms": body["latency_ms"]}


def test_health_is_503_when_the_database_is_unreachable(client, monkeypatch):
    monkeypatch.setattr(db, "probe", lambda: db.Probe(ok=False, latency_ms=None, error="OperationalError: refused"))
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"
    assert report(client)["status"] == "down"


def test_a_clean_report(client):
    body = report(client)
    assert body["status"] == "ok"
    assert body["database"]["ok"] is True
    assert body["events"] == []
    assert body["pool"]["max_size"] >= 1


def test_one_failed_connection_is_retried_and_warned(client, monkeypatch):
    flaky(monkeypatch, failures=1)
    assert client.get("/api/filters").status_code == 200
    body = report(client)
    assert body["status"] == "degraded"
    assert body["counters"]["retries"] == 1
    assert body["counters"]["retries_recovered"] == 1
    [event] = body["events"]
    assert event["kind"] == "retry"
    assert event["severity"] == "warning"
    assert event["path"] == "/api/filters"
    assert "succeeded on retry" in event["message"]


def test_a_full_pool_after_the_retry_is_busy(client, monkeypatch, caplog):
    flaky(monkeypatch, failures=2)
    with caplog.at_level(logging.WARNING, logger="invo.api"):
        response = client.get("/api/outcomes-by-source")
    assert response.status_code == 503
    assert response.json() == {"detail": "database is busy, retry shortly"}
    assert response.headers["Retry-After"] == "2"
    body = report(client)
    assert [e["kind"] for e in body["events"]] == ["pool_busy", "retry"]
    assert body["counters"]["failed_requests"] == 1
    assert "waiting" in body["events"][0]["message"]
    assert any("pool_busy" in r.getMessage() for r in caplog.records)


def test_an_unreachable_database_is_reported_as_unavailable(client, monkeypatch):
    flaky(monkeypatch, failures=2)
    monkeypatch.setattr(db, "probe", lambda: db.Probe(ok=False, latency_ms=None, error="OperationalError: refused"))
    response = client.get("/api/outcomes-by-source")
    assert response.status_code == 503
    assert response.json() == {"detail": "database is unavailable, retry shortly"}
    events = report(client)["events"]
    assert events[0]["kind"] == "db_unavailable"
    assert "refused" in events[0]["message"]


def test_a_query_that_loses_its_connection_is_unavailable(client, monkeypatch):
    def broken(*_args, **_kwargs):
        raise psycopg.OperationalError("server closed the connection unexpectedly")

    monkeypatch.setattr(queries, "get_outcomes_by_source", broken)
    response = client.get("/api/outcomes-by-source")
    assert response.status_code == 503
    assert report(client)["counters"]["db_unavailable"] == 1


def test_unexpected_errors_are_recorded(client, monkeypatch):
    def crash(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(queries, "get_outcomes_by_source", crash)
    raw = TestClient(app, raise_server_exceptions=False)
    assert raw.get("/api/outcomes-by-source").status_code == 500
    body = report(client)
    assert body["counters"]["server_error"] == 1
    assert body["events"][0]["message"] == "RuntimeError: boom"


def test_health_and_diagnostics_polls_are_not_counted(client):
    client.get("/api/health")
    client.get("/api/diagnostics")
    client.get("/api/filters")
    assert report(client)["counters"]["requests"] == 1


def test_pool_usage_is_tracked_per_minute_and_per_endpoint(client):
    client.get("/api/outcomes-by-source")
    client.get("/api/outcomes-by-source")
    body = client.get("/api/diagnostics").json()
    assert body["pool_history"]
    assert all(m["peak_in_use"] >= 1 for m in body["pool_history"])
    sources = next(e for e in body["pool_endpoints"] if e["path"] == "/api/outcomes-by-source")
    assert sources["connections"] >= 2
    assert sources["purpose"]
    assert sources["max_hold_ms"] >= sources["avg_hold_ms"] >= 0
