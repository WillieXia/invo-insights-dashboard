FULL = {"from": "2026-09-01", "to": "2026-10-30"}
OUTCOMES = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]


import pytest


@pytest.mark.parametrize(
    "params",
    [
        FULL,
        {},
        {**FULL, "outcome": "booked"},
        {**FULL, "source": ["Search - Core Services", "Unattributed"]},
    ],
)
def test_outcomes_rows_add_up_to_the_summary(client, params):
    rows = client.get("/api/outcomes-by-source", params=params).json()
    summary = client.get("/api/summary", params=params).json()
    assert sum(r["total"] for r in rows) == summary["calls"]
    assert sum(r["answered"] for r in rows) == summary["answered"]
    assert sum(r["booked"] for r in rows) == summary["booked"]
    assert sum(r["qualified_lead"] for r in rows) == summary["qualified_leads"]
    assert round(sum(r["revenue"] for r in rows), 2) == round(summary["revenue"], 2)


def test_summary_full_range(client):
    body = client.get("/api/summary", params=FULL).json()
    assert body["calls"] == 5000
    assert round(body["answer_rate"] * 100, 1) == 78.9
    assert float(body["revenue"]) == 432894.0
    assert body["revenue_per_call"] == 86.58


def test_summary_default_window_is_last_seven_days(client):
    body = client.get("/api/summary").json()
    assert 0 < body["calls"] < 5000


def test_outcomes_by_source_sums_to_total(client):
    rows = client.get("/api/outcomes-by-source", params=FULL).json()
    assert sum(r["total"] for r in rows) == 5000
    unattributed = next(r for r in rows if r["source"] == "Unattributed")
    assert unattributed["total"] == 144
    for r in rows:
        assert sum(r[o] for o in OUTCOMES) == r["total"]


def test_outcome_filter_narrows_results(client):
    rows = client.get("/api/outcomes-by-source", params={**FULL, "outcome": "booked"}).json()
    assert rows
    for r in rows:
        assert r["booked"] == r["total"]


def test_invalid_params_return_400(client):
    assert client.get("/api/summary", params={"outcome": "nope"}).status_code == 400
    assert client.get("/api/summary", params={"from": "garbage"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2026-10-30", "to": "2026-09-01"}).status_code == 400
    assert client.get("/api/summary", params={"from": "2020-01-01", "to": "2026-10-30"}).status_code == 400


def test_sql_injection_is_inert(client):
    r = client.get("/api/summary", params={**FULL, "source": "x'; DROP TABLE calls; --"})
    assert r.status_code == 200
    assert r.json()["calls"] == 0
    assert client.get("/api/summary", params=FULL).json()["calls"] == 5000
