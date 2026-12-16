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
