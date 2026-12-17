import pytest

from app.db import cursor, one


@pytest.fixture(scope="module")
def insights(client, truth):
    return client.get("/api/insights", params=truth["full"]).json()


def test_duration_sections_cover_the_expected_calls(client, truth, insights):
    summary = client.get("/api/summary", params=truth["full"]).json()
    assert sum(d["calls"] for d in insights["duration"]) == summary["calls"]
    assert [b["band"] for b in insights["duration_bands"]] == [0, 1, 2, 3, 4, 5]
    assert sum(b["calls"] for b in insights["duration_bands"]) == summary["answered"]
    assert sum(b["booked"] for b in insights["duration_bands"]) == summary["booked"]
    for spread in insights["duration"]:
        assert spread["p10"] <= spread["p25"] <= spread["p50"] <= spread["p75"] <= spread["p90"]


def test_heatmap_and_sources_cover_every_call(client, truth, insights):
    summary = client.get("/api/summary", params=truth["full"]).json()
    assert sum(c["calls"] for c in insights["heatmap"]) == summary["calls"]
    assert sum(c["answered"] for c in insights["heatmap"]) == summary["answered"]
    assert all(1 <= c["weekday"] <= 7 and 0 <= c["hour"] <= 23 for c in insights["heatmap"])
    assert sum(s["calls"] for s in insights["sources"]) == summary["calls"]
    assert sum(s["booked"] for s in insights["sources"]) == summary["booked"]


def test_booking_value_sections_agree(client, truth, insights):
    summary = client.get("/api/summary", params=truth["full"]).json()
    stats = insights["value_stats"]
    assert stats["bookings"] == summary["booked"]
    assert sum(b["count"] for b in insights["value_bins"]) == summary["booked"]


def test_caller_journey_charts_count_each_booking_caller_once(insights):
    callers = sum(b["count"] for b in insights["calls_to_book"])
    assert callers == sum(b["count"] for b in insights["days_to_book"])
    assert all(1 <= b["key"] <= 5 for b in insights["calls_to_book"])


def test_follow_up_counts_never_exceed_their_origin(insights):
    for name in ("missed", "voicemail"):
        f = insights[name]
        assert f["callback_24h"] <= f["callback_7d"] <= f["total"]
        assert f["booked_7d"] <= f["callback_7d"]


def test_caller_segments_split_answered_calls(client, truth, insights):
    summary = client.get("/api/summary", params=truth["full"]).json()
    assert sum(s["calls"] for s in insights["segments"]) == summary["answered"]
    assert sum(s["booked"] for s in insights["segments"]) == summary["booked"]


def test_agents_only_include_answered_calls_with_an_agent(client, truth, insights):
    with cursor() as cur:
        cur.execute(
            "SELECT count(*) AS n FROM calls WHERE NOT is_pseudo AND answered AND agent_id IS NOT NULL "
            "AND started_at >= %(start)s::timestamptz AND started_at < %(end)s::timestamptz + interval '1 day'",
            {"start": truth["full"]["from"], "end": truth["full"]["to"]},
        )
        expected = one(cur)["n"]
    assert sum(a["calls"] for a in insights["agents"]) == expected
    assert all(a["expected_booked"] > 0 for a in insights["agents"])


def test_outcome_filter_limits_the_origin_calls(client, truth):
    booked = client.get("/api/insights", params={**truth["full"], "outcome": "booked"}).json()
    summary = client.get("/api/summary", params={**truth["full"], "outcome": "booked"}).json()
    assert sum(s["calls"] for s in booked["sources"]) == summary["calls"]
    assert booked["missed"]["total"] == 0
    assert booked["voicemail"]["total"] == 0


def test_hourly_style_bad_input_is_rejected(client):
    assert client.get("/api/insights", params={"from": "nope"}).status_code == 400


def test_follow_up_windows_exclude_calls_too_recent_to_have_a_full_week(client, truth):
    full = client.get("/api/insights", params=truth["full"]).json()
    with cursor() as cur:
        cur.execute(
            """
            SELECT count(*) AS n FROM calls
            WHERE NOT is_pseudo AND COALESCE(outcome, CASE WHEN answered THEN 'unknown' ELSE 'missed' END) = 'missed'
              AND started_at <= (SELECT max(started_at) FROM calls WHERE NOT is_pseudo) - interval '7 days'
            """
        )
        eligible = one(cur)["n"]
    assert full["missed"]["total"] == eligible


def test_open_leads_never_exceed_qualified_calls(insights):
    for source in insights["sources"]:
        assert 0 <= source["open_leads"] <= source["qualified_leads"]


def test_open_leads_count_each_caller_once(insights):
    with cursor() as cur:
        cur.execute(
            """
            SELECT count(DISTINCT q.caller_number_hash) AS n FROM calls q
            WHERE NOT q.is_pseudo AND q.outcome = 'qualified_lead'
              AND NOT EXISTS (
                SELECT 1 FROM calls b WHERE b.caller_number_hash = q.caller_number_hash
                AND b.outcome = 'booked' AND b.started_at >= q.started_at AND NOT b.is_pseudo)
            """
        )
        callers = one(cur)["n"]
    assert sum(s["open_leads"] for s in insights["sources"]) <= callers


def test_every_call_has_a_caller_so_journeys_cannot_drop_unlinkable_bookings(insights):
    with cursor() as cur:
        cur.execute(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = 'calls' AND column_name = 'caller_number_hash'"
        )
        assert one(cur)["is_nullable"] == "NO"
        cur.execute("SELECT count(*) AS n FROM calls WHERE caller_number_hash IS NULL")
        assert one(cur)["n"] == 0
