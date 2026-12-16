from datetime import timedelta

import psycopg
import pytest
from fastapi import HTTPException

from app.db import cursor
from app.filters import get_filters


def resolve(**overrides):
    args = {"from_": None, "to": None, "source": [], "outcome": [], "location": [], "include_pseudo": False}
    args.update(overrides)
    return get_filters(**args)


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == body["database"] == "ok"
    assert body["latency_ms"] >= 0


def test_filter_options(client, truth):
    body = client.get("/api/filters").json()
    ids = [s["id"] for s in body["sources"]]
    assert "unattributed" in ids
    assert len(ids) == len(set(ids)) == truth["sources"]
    campaign = truth["campaign"]
    assert next(s for s in body["sources"] if s["id"] == campaign["id"]) == campaign
    assert "unknown" in body["outcomes"]
    assert body["max_window_days"] == 1096


def test_default_window_is_seven_days_of_data():
    f = resolve()
    assert f.end - f.start == timedelta(days=7)


def test_explicit_dates_are_inclusive_of_the_end_day():
    f = resolve(from_="2026-09-01", to="2026-10-30")
    assert f.start.isoformat() == "2026-09-01T00:00:00+00:00"
    assert f.end.isoformat() == "2026-10-31T00:00:00+00:00"


def test_one_year_window_is_allowed():
    f = resolve(from_="2025-10-31", to="2026-10-30")
    assert f.end - f.start == timedelta(days=365)
    leap = resolve(from_="2027-03-01", to="2028-02-29")
    assert leap.end - leap.start == timedelta(days=366)


def test_three_year_window_is_the_limit():
    f = resolve(from_="2023-10-31", to="2026-10-30")
    assert f.end - f.start == timedelta(days=1096)
    with pytest.raises(HTTPException) as error:
        resolve(from_="2023-10-30", to="2026-10-30")
    assert error.value.status_code == 400


@pytest.mark.parametrize(
    "overrides",
    [
        {"outcome": ["nope"]},
        {"from_": "garbage"},
        {"from_": "2026-10-30", "to": "2026-09-01"},
        {"from_": "2020-01-01", "to": "2026-10-30"},
        {"source": ["s"] * 21},
        {"source": ["Search - Core Services"]},
        {"source": ["x'; DROP TABLE calls; --"]},
    ],
)
def test_invalid_filters_return_400(overrides):
    with pytest.raises(HTTPException) as error:
        resolve(**overrides)
    assert error.value.status_code == 400


def test_dashboard_role_is_read_only():
    with pytest.raises(psycopg.Error):
        with cursor() as cur:
            cur.execute("DELETE FROM calls")
    with pytest.raises(psycopg.Error):
        with cursor() as cur:
            cur.execute("SELECT count(*) FROM raw.calls")
