import pytest
from fastapi.testclient import TestClient

from app.db import cursor, get_pool, one
from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    get_pool().close()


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
                   (SELECT count(*) FROM campaigns) AS campaigns
            FROM calls
            """
        )
        t = dict(one(cur))
        cur.execute(
            """
            SELECT p.campaign_id AS id, p.name, p.channel
            FROM campaigns p
            WHERE EXISTS (SELECT 1 FROM calls c WHERE c.campaign_id = p.campaign_id AND c.outcome = 'booked')
            ORDER BY p.campaign_id
            LIMIT 1
            """
        )
        t["campaign"] = dict(one(cur))
    t["full"] = {"from": t["first_day"].isoformat(), "to": t["last_day"].isoformat()}
    t["days"] = (t["last_day"] - t["first_day"]).days + 1
    t["sources"] = t["campaigns"] + (1 if t["unattributed"] else 0)
    return t
