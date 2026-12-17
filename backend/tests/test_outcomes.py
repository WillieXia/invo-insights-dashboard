import re
from datetime import timedelta

import pytest

from app.db import cursor, one
from app.queries import STORED_OUTCOMES

OUTCOMES = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]


@pytest.mark.parametrize(
    "case",
    ["full", "default", "booked", "campaign_and_unattributed", "unattributed"],
)
def test_outcomes_rows_add_up_to_the_summary(client, truth, case):
    full = truth["full"]
    params = {
        "full": full,
        "default": {},
        "booked": {**full, "outcome": "booked"},
        "campaign_and_unattributed": {**full, "source": [truth["campaign"]["id"], "unattributed"]},
        "unattributed": {**full, "source": ["unattributed"]},
    }[case]
    rows = client.get("/api/outcomes-by-source", params=params).json()
    summary = client.get("/api/summary", params=params).json()
    assert sum(r["total"] for r in rows) == summary["calls"]
    assert sum(r["answered"] for r in rows) == summary["answered"]
    assert sum(r["booked"] for r in rows) == summary["booked"]
    assert sum(r["qualified_lead"] for r in rows) == summary["qualified_leads"]
    assert round(sum(r["revenue"] for r in rows), 2) == round(summary["revenue"], 2)


def test_summary_full_range(client, truth):
    body = client.get("/api/summary", params=truth["full"]).json()
    assert body["calls"] == truth["calls"]
    assert body["answered"] == truth["answered"]
    assert body["answer_rate"] == round(truth["answered"] / truth["calls"], 4)
    assert body["revenue"] == pytest.approx(truth["revenue"])
    assert body["revenue_per_call"] == round(truth["revenue"] / truth["calls"], 2)


def test_summary_default_window_is_last_seven_days(client, truth):
    body = client.get("/api/summary").json()
    assert 0 < body["calls"] < truth["calls"]


def test_outcomes_by_source_sums_to_total(client, truth):
    rows = client.get("/api/outcomes-by-source", params=truth["full"]).json()
    assert sum(r["total"] for r in rows) == truth["calls"]
    unattributed = next(r for r in rows if r["source_id"] == "unattributed")
    assert unattributed["source"] == "Unattributed"
    assert unattributed["total"] == truth["unattributed"]
    ids = [r["source_id"] for r in rows]
    assert len(ids) == len(set(ids)) == truth["sources"]
    for r in rows:
        assert sum(r[o] for o in OUTCOMES) == r["total"]


def test_outcome_filter_narrows_results(client, truth):
    rows = client.get("/api/outcomes-by-source", params={**truth["full"], "outcome": "booked"}).json()
    assert rows
    for r in rows:
        assert r["booked"] == r["total"]


def test_invalid_params_return_400(client):
    assert client.get("/api/summary", params={"outcome": "nope"}).status_code == 400
    assert client.get("/api/summary", params={"from": "garbage"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2026-10-30", "to": "2026-09-01"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2020-01-01", "to": "2026-10-30"}).status_code == 400


def test_sql_injection_is_inert(client, truth):
    full = truth["full"]
    r = client.get("/api/summary", params={**full, "source": "x'; DROP TABLE calls; --"})
    assert r.status_code == 400
    unknown = client.get("/api/summary", params={**full, "source": "cmp_does_not_exist"})
    assert unknown.status_code == 200
    assert unknown.json()["calls"] == 0
    assert client.get("/api/summary", params=full).json()["calls"] == truth["calls"]


def test_stored_outcomes_match_the_schema_check():
    with cursor() as cur:
        cur.execute(
            "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint "
            "WHERE conrelid = 'calls'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%outcome%'"
        )
        definition = one(cur)["definition"]
    assert set(re.findall(r"'([a-z_]+)'", definition)) == set(STORED_OUTCOMES)


@pytest.mark.parametrize("outcome", OUTCOMES)
def test_each_outcome_filter_matches_its_label_counts(client, truth, outcome):
    unfiltered = client.get("/api/outcomes-by-source", params=truth["full"]).json()
    expected = sum(r[outcome] for r in unfiltered)
    filtered = client.get("/api/summary", params={**truth["full"], "outcome": outcome}).json()
    assert filtered["calls"] == expected


def test_combined_outcome_filter_is_a_union(client, truth):
    unfiltered = client.get("/api/outcomes-by-source", params=truth["full"]).json()
    expected = sum(r["missed"] + r["unknown"] for r in unfiltered)
    filtered = client.get("/api/summary", params={**truth["full"], "outcome": ["missed", "unknown"]}).json()
    assert filtered["calls"] == expected


def test_timestamp_bounds_split_a_range_without_overlap(client, truth):
    first, last = truth["full"]["from"], truth["full"]["to"]
    middle = truth["first_day"] + timedelta(days=truth["days"] // 2)
    cut = f"{middle.isoformat()}T12:34:56Z"
    whole = client.get("/api/summary", params={"from": first, "to": last}).json()["calls"]
    before = client.get("/api/summary", params={"from": first, "to": cut}).json()["calls"]
    after = client.get("/api/summary", params={"from": cut, "to": last}).json()["calls"]
    assert before + after == whole
    assert before > 0 and after > 0


def test_timestamp_to_matches_the_inclusive_date_it_ends(client, truth):
    day = truth["first_day"].isoformat()
    next_midnight = f"{(truth['first_day'] + timedelta(days=1)).isoformat()}T00:00:00Z"
    by_date = client.get("/api/summary", params={"from": day, "to": day}).json()["calls"]
    by_instant = client.get("/api/summary", params={"from": day, "to": next_midnight}).json()["calls"]
    assert by_date == by_instant


def test_source_spend_is_budget_times_elapsed_active_time(client, truth):
    rows = client.get("/api/outcomes-by-source", params=truth["full"]).json()
    with cursor() as cur:
        cur.execute(
            """
            SELECT c.campaign_id,
                   (max(cm.daily_budget_usd) * extract(epoch FROM least(
                       (max(c.started_at)::date + 1)::timestamptz,
                       (SELECT max(started_at) FROM calls WHERE NOT is_pseudo)
                   ) - min(c.started_at)::date::timestamptz) / 86400)::float8 AS spend
            FROM calls c JOIN campaigns cm ON cm.campaign_id = c.campaign_id
            WHERE NOT c.is_pseudo
            GROUP BY 1
            """
        )
        expected = {r["campaign_id"]: r["spend"] for r in cur.fetchall()}
    for row in rows:
        assert row["spend"] == pytest.approx(expected.get(row["source_id"], 0))


@pytest.mark.parametrize("outcome", ["booked", "voicemail", "unknown"])
def test_spend_ignores_the_outcome_filter(client, truth, outcome):
    full = {r["source_id"]: r["spend"] for r in client.get("/api/outcomes-by-source", params=truth["full"]).json()}
    rows = client.get("/api/outcomes-by-source", params={**truth["full"], "outcome": outcome}).json()
    filtered = {r["source_id"]: r["spend"] for r in rows}
    paid = {k for k, v in full.items() if v > 0}
    assert paid <= set(filtered)
    for source_id in paid:
        assert filtered[source_id] == pytest.approx(full[source_id])
    assert sum(filtered.values()) == pytest.approx(sum(full.values()))


def test_offices_split_calls_and_spend_without_loss(client, truth):
    offices = client.get("/api/offices", params=truth["full"]).json()
    sources = client.get("/api/outcomes-by-source", params=truth["full"]).json()
    assert sum(o["calls"] for o in offices) == truth["calls"]
    assert sum(o["answered"] for o in offices) == truth["answered"]
    assert sum(o["revenue"] for o in offices) == pytest.approx(truth["revenue"])
    assert sum(o["booked"] for o in offices) == sum(r["booked"] for r in sources)
    assert sum(o["spend"] for o in offices) == pytest.approx(sum(r["spend"] for r in sources))
    assert len({o["location_id"] for o in offices}) == len(offices)


def test_offices_respect_the_source_filter(client, truth):
    campaign = truth["campaign"]["id"]
    params = {**truth["full"], "source": campaign}
    offices = client.get("/api/offices", params=params).json()
    summary = client.get("/api/summary", params=params).json()
    source = next(r for r in client.get("/api/outcomes-by-source", params=params).json() if r["source_id"] == campaign)
    assert sum(o["calls"] for o in offices) == summary["calls"]
    assert sum(o["spend"] for o in offices) == pytest.approx(source["spend"])


def test_location_filter_narrows_every_view_to_those_offices(client, truth):
    offices = client.get("/api/offices", params=truth["full"]).json()
    picked = [o["location_id"] for o in offices[:2]]
    params = {**truth["full"], "location": picked}
    summary = client.get("/api/summary", params=params).json()
    sources = client.get("/api/outcomes-by-source", params=params).json()
    filtered = client.get("/api/offices", params=params).json()
    assert {o["location_id"] for o in filtered} == set(picked)
    assert summary["calls"] == sum(o["calls"] for o in offices[:2]) == sum(r["total"] for r in sources)
    assert sum(r["spend"] for r in sources) == pytest.approx(sum(o["spend"] for o in offices[:2]))
    assert all(r["office"] in {o["name"] for o in offices[:2]} for r in client.get("/api/calls", params=params).json())


def test_filter_options_list_real_locations(client):
    body = client.get("/api/filters").json()
    with cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM locations WHERE NOT is_pseudo")
        expected = cur.fetchone()["n"]
    assert len(body["locations"]) == expected
    assert all({"id", "name", "timezone"} <= set(loc) for loc in body["locations"])


def test_invalid_location_ids_are_rejected(client, truth):
    assert client.get("/api/summary", params={**truth["full"], "location": "x;drop"}).status_code == 400


@pytest.mark.parametrize("narrow", ["none", "location", "source"])
def test_daily_history_adds_up_to_the_window_totals(client, truth, narrow):
    end = truth["last_day"]
    params = {"from": (end - timedelta(days=29)).isoformat(), "to": end.isoformat()}
    if narrow == "location":
        params["location"] = client.get("/api/filters").json()["locations"][0]["id"]
    if narrow == "source":
        params["source"] = truth["campaign"]["id"]
    days = client.get("/api/history", params=params).json()
    sources = client.get("/api/outcomes-by-source", params=params).json()
    summary = client.get("/api/summary", params=params).json()
    paid = [r for r in sources if r["spend"] > 0]
    assert len(days) == 30
    assert sum(d["calls"] for d in days) == summary["calls"]
    assert sum(d["answered"] for d in days) == summary["answered"]
    assert sum(d["revenue"] for d in days) == pytest.approx(summary["revenue"])
    assert sum(d["spend"] for d in days) == pytest.approx(sum(r["spend"] for r in sources))
    assert sum(d["paid_calls"] for d in days) == sum(r["total"] for r in paid)
    assert sum(d["paid_booked"] for d in days) == sum(r["booked"] for r in paid)
    assert sum(d["paid_revenue"] for d in days) == pytest.approx(sum(r["revenue"] for r in paid))


def test_hourly_history_matches_daily_totals(client, truth):
    end = truth["last_day"]
    params = {"from": (end - timedelta(days=6)).isoformat(), "to": end.isoformat()}
    daily = client.get("/api/history", params=params).json()
    hourly = client.get("/api/history", params={**params, "granularity": "hour"}).json()
    assert len(daily) == 7
    assert len(hourly) == 7 * 24
    for key in ("calls", "answered", "booked", "paid_calls", "paid_booked"):
        assert sum(h[key] for h in hourly) == sum(d[key] for d in daily)
    assert sum(h["spend"] for h in hourly) == pytest.approx(sum(d["spend"] for d in daily))
    assert sum(h["paid_revenue"] for h in hourly) == pytest.approx(sum(d["paid_revenue"] for d in daily))


def test_hourly_history_is_limited_to_thirty_one_days(client):
    allowed = {"from": "2026-09-01", "to": "2026-10-01", "granularity": "hour"}
    assert len(client.get("/api/history", params=allowed).json()) == 31 * 24
    assert client.get("/api/history", params={**allowed, "to": "2026-10-02"}).status_code == 400


def test_office_paid_metrics_match_paid_sources(client, truth):
    offices = client.get("/api/offices", params=truth["full"]).json()
    paid = [r for r in client.get("/api/outcomes-by-source", params=truth["full"]).json() if r["spend"] > 0]
    assert sum(o["paid_booked"] for o in offices) == sum(r["booked"] for r in paid)
    assert sum(o["paid_revenue"] for o in offices) == pytest.approx(sum(r["revenue"] for r in paid))
    assert all(o["paid_booked"] <= o["booked"] and o["paid_revenue"] <= o["revenue"] + 1e-6 for o in offices)


def test_hourly_spend_covers_a_partial_last_day(client, truth):
    latest = client.get("/api/filters").json()["max_date"]
    start = (truth["last_day"] - timedelta(days=2)).isoformat()
    params = {"from": start, "to": latest}
    daily = client.get("/api/history", params=params).json()
    hourly = client.get("/api/history", params={**params, "granularity": "hour"}).json()
    assert sum(h["spend"] for h in hourly) == pytest.approx(sum(d["spend"] for d in daily))
    with cursor() as cur:
        cur.execute(
            "SELECT COALESCE(sum(daily_budget_usd), 0)::float8 AS budget, "
            "(SELECT max(started_at) FROM calls WHERE NOT is_pseudo) AS clock "
            "FROM campaigns WHERE NOT is_pseudo AND daily_budget_usd > 0"
        )
        row = one(cur)
    budget, clock = row["budget"], row["clock"]
    assert max(h["spend"] for h in hourly) <= budget / 24 + 1e-6
    assert max(d["spend"] for d in daily) <= budget + 1e-6
    elapsed = (clock - clock.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds() / 86400
    assert daily[-1]["spend"] <= budget * elapsed + 1e-6
    assert all(h["spend"] == 0 for h in hourly if h["bucket"] > clock.isoformat())
