import pytest

OUTCOMES = ["booked", "qualified_lead", "not_qualified", "missed", "voicemail", "unknown"]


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
    unattributed = next(r for r in rows if r["source"] == "Unattributed")
    assert unattributed["total"] == truth["unattributed"]
    assert len(rows) == truth["sources"]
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
    assert r.status_code == 200
    assert r.json()["calls"] == 0
    assert client.get("/api/summary", params=full).json()["calls"] == truth["calls"]
