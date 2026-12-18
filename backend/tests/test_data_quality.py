from app import queries


def test_data_quality_reports_the_load_audit(client, truth):
    report = client.get("/api/diagnostics").json()["data_quality"]
    checks = {c["check_name"]: c for c in report["checks"]}
    assert {"raw_rows", "duplicate_rows", "loaded_rows", "missing_campaign", "answered_no_outcome"} <= set(checks)
    assert checks["loaded_rows"]["rows"] == truth["calls"]
    assert checks["raw_rows"]["rows"] - checks["duplicate_rows"]["rows"] == checks["loaded_rows"]["rows"]
    assert checks["missing_campaign"]["rows"] == truth["unattributed"]
    assert sum(s["calls"] for s in report["by_source"]) == truth["calls"]
    assert sum(s["flagged"] for s in report["by_source"]) == sum(f["rows"] for f in report["flags"])
    assert [c["check_name"] for c in report["checks"]][:3] == ["raw_rows", "duplicate_rows", "loaded_rows"]


def test_data_quality_is_computed_once_per_load(client, monkeypatch):
    calls = []
    real = queries.get_data_quality

    def counting():
        calls.append(1)
        return real()

    queries._data_quality_cache.clear()
    monkeypatch.setattr(queries, "get_data_quality", counting)
    first = client.get("/api/diagnostics").json()["data_quality"]
    second = client.get("/api/diagnostics").json()["data_quality"]
    assert first == second
    assert len(calls) == 1
