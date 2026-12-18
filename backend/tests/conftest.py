import pytest
from fastapi.testclient import TestClient

from app import insights, reconcile
from app.db import close_pool, cursor, one
from app.main import app


@pytest.fixture(autouse=True)
def _fresh_insights_cache():
    insights._cache.clear()
    yield
    insights._cache.clear()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        reconcile.run_once()
        yield c
    close_pool()


@pytest.fixture(scope="session")
def totals(client):
    def get(params: dict | None = None) -> dict:
        rows = client.get("/api/breakdown", params=params or {}).json()
        return {
            "calls": sum(r["calls"] for r in rows),
            "answered": sum(r["answered"] for r in rows),
            "booked": sum(r["booked"] for r in rows),
            "qualified_lead": sum(r["qualified_lead"] for r in rows),
            "revenue": sum(r["revenue"] for r in rows),
        }

    return get


@pytest.fixture(scope="session")
def truth(client):
    with cursor() as cur:
        cur.execute(
            """
            SELECT min(started_at)::date AS first_day,
                   max(started_at)::date AS last_day,
                   count(*) AS calls,
                   count(*) FILTER (WHERE answered) AS answered,
                   COALESCE(sum(revenue_usd), 0)::float8 AS revenue,
                   count(*) FILTER (WHERE campaign_id IS NULL) AS unattributed,
                   (SELECT count(*) FROM campaigns WHERE NOT is_pseudo) AS campaigns
            FROM calls
            WHERE NOT is_pseudo
            """
        )
        t = dict(one(cur))
        cur.execute(
            """
            SELECT p.campaign_id AS id, p.name, p.channel
            FROM campaigns p
            WHERE NOT p.is_pseudo
              AND EXISTS (SELECT 1 FROM calls c WHERE c.campaign_id = p.campaign_id AND c.outcome = 'booked')
            ORDER BY p.campaign_id
            LIMIT 1
            """
        )
        t["campaign"] = dict(one(cur))
    t["full"] = {"from": t["first_day"].isoformat(), "to": t["last_day"].isoformat()}
    t["days"] = (t["last_day"] - t["first_day"]).days + 1
    t["sources"] = t["campaigns"] + (1 if t["unattributed"] else 0)
    return t
