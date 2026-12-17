from datetime import timedelta

import pytest

from app.db import cursor, one


@pytest.fixture(scope="module")
def pseudo(client):
    with cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FILTER (WHERE is_pseudo) AS pseudo_calls,
                   count(*) AS all_calls,
                   (min(started_at) FILTER (WHERE is_pseudo))::date AS first_day,
                   max(started_at) FILTER (WHERE is_pseudo) AS last_at,
                   (max(started_at) FILTER (WHERE is_pseudo))::date AS last_day,
                   count(DISTINCT started_at::date) FILTER (WHERE NOT is_pseudo) AS real_days,
                   count(DISTINCT started_at::date) FILTER (
                       WHERE is_pseudo AND started_at >= (SELECT min(started_at) FROM calls WHERE NOT is_pseudo)
                   ) AS pseudo_days_in_real_range,
                   min(started_at) FILTER (WHERE NOT is_pseudo) AS real_start,
                   (max(started_at) FILTER (WHERE NOT is_pseudo))::date AS real_last_day
            FROM calls
            """
        )
        t = dict(one(cur))
        cur.execute(
            "SELECT campaign_id FROM campaigns WHERE is_pseudo AND EXISTS "
            "(SELECT 1 FROM calls c WHERE c.campaign_id = campaigns.campaign_id) ORDER BY 1 LIMIT 1"
        )
        row = cur.fetchone()
    if not t["pseudo_calls"] or row is None:
        pytest.skip("no pseudo data loaded")
    t["campaign_id"] = row["campaign_id"]
    t["history"] = {"from": t["first_day"].isoformat(), "to": t["real_last_day"].isoformat()}
    last_pseudo_day = t["real_start"].date() - timedelta(days=1)
    t["before_real"] = {"from": t["first_day"].isoformat(), "to": last_pseudo_day.isoformat()}
    return t


def test_pseudo_covers_the_history_and_every_real_day(pseudo):
    assert pseudo["first_day"] < pseudo["real_start"].date()
    assert pseudo["last_day"] >= pseudo["real_last_day"]
    assert pseudo["pseudo_days_in_real_range"] >= pseudo["real_days"]


def test_pseudo_history_spans_two_years(pseudo):
    assert (pseudo["real_start"].date() - pseudo["first_day"]).days >= 700


def test_real_calls_never_use_pseudo_sources_or_offices():
    with cursor() as cur:
        cur.execute(
            """
            SELECT count(*) AS n
            FROM calls c
            LEFT JOIN campaigns cm ON cm.campaign_id = c.campaign_id
            JOIN locations l ON l.location_id = c.location_id
            WHERE NOT c.is_pseudo AND (COALESCE(cm.is_pseudo, false) OR l.is_pseudo)
            """
        )
        assert one(cur)["n"] == 0


def test_pseudo_rows_follow_the_same_rules_as_real_rows(pseudo):
    with cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FILTER (
                       WHERE revenue_usd IS NOT NULL AND outcome IS DISTINCT FROM 'booked'
                   ) AS stray_revenue,
                   count(*) FILTER (WHERE outcome = 'booked' AND revenue_usd IS NULL) AS booked_without_revenue,
                   count(*) FILTER (WHERE NOT answered AND agent_id IS NOT NULL) AS unanswered_with_agent,
                   count(*) FILTER (
                       WHERE campaign_id IS NULL AND dq_flag IS DISTINCT FROM 'missing_campaign'
                   ) AS bad_flag,
                   count(*) FILTER (WHERE ended_at <= started_at) AS bad_times
            FROM calls WHERE is_pseudo
            """
        )
        assert set(one(cur).values()) == {0}


def test_default_views_exclude_pseudo(client, pseudo):
    assert client.get("/api/summary", params=pseudo["before_real"]).json()["calls"] == 0
    assert client.get("/api/calls", params=pseudo["before_real"]).json() == []
    rows = client.get("/api/calls", params={"limit": 200}).json()
    assert rows and not any(r["is_pseudo"] for r in rows)


def test_include_pseudo_adds_the_history(client, pseudo):
    body = client.get("/api/summary", params={**pseudo["history"], "include_pseudo": True}).json()
    assert body["calls"] == pseudo["all_calls"]
    only = client.get("/api/summary", params=pseudo["history"]).json()
    assert only["calls"] == pseudo["all_calls"] - pseudo["pseudo_calls"]


def test_feed_marks_pseudo_calls(client, pseudo):
    rows = client.get("/api/calls", params={**pseudo["before_real"], "include_pseudo": True, "limit": 50}).json()
    assert rows and all(r["is_pseudo"] for r in rows)


def test_charts_agree_with_the_toggle(client, pseudo):
    params = {**pseudo["history"], "include_pseudo": True}
    summary = client.get("/api/summary", params=params).json()
    days = client.get("/api/volume", params={**params, "granularity": "day"}).json()
    by_source = client.get("/api/outcomes-by-source", params=params).json()
    assert sum(d["calls"] for d in days) == summary["calls"]
    assert sum(r["total"] for r in by_source) == summary["calls"]
    assert any(r["source_id"].startswith("pseudo_") for r in by_source)
    default_sources = client.get("/api/outcomes-by-source", params=pseudo["history"]).json()
    assert not any(r["source_id"].startswith("pseudo_") for r in default_sources)


def test_filter_options_follow_the_toggle(client, pseudo):
    real_only = client.get("/api/filters").json()
    everything = client.get("/api/filters", params={"include_pseudo": True}).json()
    assert real_only["has_pseudo"] and everything["has_pseudo"]
    assert real_only["real_start"] == everything["real_start"]
    assert real_only["min_date"] == real_only["real_start"]
    assert everything["min_date"] < real_only["min_date"]
    assert real_only["max_date"][:10] == everything["max_date"][:10]
    assert everything["max_date"] >= real_only["max_date"]
    assert not any(s["id"].startswith("pseudo_") for s in real_only["sources"])
    assert any(s["id"] == pseudo["campaign_id"] for s in everything["sources"])


def test_pseudo_source_filter_is_empty_without_the_toggle(client, pseudo):
    params = {**pseudo["before_real"], "source": pseudo["campaign_id"]}
    assert client.get("/api/summary", params=params).json()["calls"] == 0
    assert client.get("/api/summary", params={**params, "include_pseudo": True}).json()["calls"] > 0


def test_pseudo_callers_return_on_the_real_time_scale(pseudo):
    with cursor() as cur:
        cur.execute(
            """
            SELECT is_pseudo,
                   count(prev)::float8 / count(*) AS share,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM started_at - prev) / 86400) AS gap
            FROM (
                SELECT is_pseudo, started_at,
                       lag(started_at) OVER (PARTITION BY is_pseudo, caller_number_hash ORDER BY started_at) AS prev
                FROM calls
            ) t
            GROUP BY is_pseudo
            """
        )
        stats = {r["is_pseudo"]: r for r in cur.fetchall()}
    real, fake = stats[False], stats[True]
    if real["share"] < 0.01:
        assert fake["share"] < 0.01
        return
    assert abs(fake["share"] - real["share"]) < 0.15
    assert fake["gap"] <= 3 * real["gap"] + 1
