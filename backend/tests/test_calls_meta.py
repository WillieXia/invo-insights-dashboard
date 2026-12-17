from datetime import UTC, datetime

import pytest

from app import calls_meta, queries, reconcile
from app.db import cursor
from app.filters import latest_call_time

FIELDS = ("first_call", "last_call", "first_real", "last_real", "has_pseudo", "unattributed_any", "unattributed_real")


def _trusted(monkeypatch, trusted: bool) -> None:
    monkeypatch.setattr(reconcile, "meta_is_trusted", lambda now=None: trusted)
    monkeypatch.setattr(queries, "_filter_cache", {})


def test_stored_values_match_calls(client, monkeypatch):
    _trusted(monkeypatch, True)
    with cursor() as cur:
        stored = calls_meta.stored(cur)
        cur.execute(calls_meta.LIVE_SQL)
        live = cur.fetchone()
    assert stored is not None
    assert stored["version"] > 0
    assert {k: stored[k] for k in FIELDS} == {k: live[k] for k in FIELDS}


def test_reconciliation_checks_the_stored_values(client):
    assert reconcile.run_once().meta_matches is True


@pytest.mark.parametrize("include_pseudo", (False, True))
def test_filters_from_stored_values_equal_live_ones(client, monkeypatch, include_pseudo):
    _trusted(monkeypatch, False)
    live = queries.get_filter_options(include_pseudo)
    _trusted(monkeypatch, True)
    assert queries.get_filter_options(include_pseudo) == live


@pytest.mark.parametrize("include_pseudo", (False, True))
def test_latest_call_from_stored_values_equals_live(client, monkeypatch, include_pseudo):
    _trusted(monkeypatch, False)
    live = latest_call_time(include_pseudo)
    _trusted(monkeypatch, True)
    assert latest_call_time(include_pseudo) == live


def test_filters_are_cached_until_the_version_changes(client, monkeypatch):
    _trusted(monkeypatch, True)
    first = queries.get_filter_options(True)
    version = queries._filter_cache[True][0]
    queries._filter_cache[True] = (version, {"cached": True})
    assert queries.get_filter_options(True) == {"cached": True}
    assert queries.get_filter_options(False) != {"cached": True}
    current = calls_meta.current
    monkeypatch.setattr(calls_meta, "current", lambda cur: {**current(cur), "version": version + 1})
    assert queries.get_filter_options(True) == first


def test_callers_cannot_change_the_cached_filters(client, monkeypatch):
    _trusted(monkeypatch, True)
    first = queries.get_filter_options(True)
    expected = len(first["sources"])
    first["sources"].clear()
    second = queries.get_filter_options(True)
    second["locations"].clear()
    assert len(queries.get_filter_options(True)["sources"]) == expected
    assert queries.get_filter_options(True)["locations"]


def test_untrusted_values_are_read_live_and_not_cached(client, monkeypatch):
    _trusted(monkeypatch, False)
    first = queries.get_filter_options(True)
    assert queries.get_filter_options(True) is not first
    assert queries._filter_cache == {}


def test_meta_is_only_trusted_after_a_recent_matching_check(monkeypatch):
    now = datetime.now(UTC)
    for state, trusted in (
        (reconcile.State(), False),
        (reconcile.State(checked_at=now, meta_matches=None), False),
        (reconcile.State(checked_at=now, meta_matches=False), False),
        (reconcile.State(checked_at=now, meta_matches=True), True),
        (reconcile.State(checked_at=datetime(2020, 1, 1, tzinfo=UTC), meta_matches=True), False),
    ):
        monkeypatch.setattr(reconcile, "snapshot", lambda state=state: state)
        assert reconcile.meta_is_trusted(now) is trusted


def test_diagnostics_flags_a_failed_meta_check(client, monkeypatch):
    state = reconcile.State(checked_at=datetime.now(UTC), days_checked=790, meta_error="QueryCanceled")
    monkeypatch.setattr(reconcile, "snapshot", lambda: state)
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert "QueryCanceled" in status["message"]


def test_diagnostics_flags_drifted_meta(client, monkeypatch):
    state = reconcile.State(checked_at=datetime.now(UTC), days_checked=790, meta_matches=False)
    monkeypatch.setattr(reconcile, "snapshot", lambda: state)
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert "calls_meta" in status["message"]


def test_a_missing_calls_meta_only_fails_the_meta_check(client, monkeypatch):
    monkeypatch.setattr(reconcile, "_state", reconcile.State())
    monkeypatch.setattr(reconcile, "META_PRESENT_SQL", "SELECT false AS present")
    state = reconcile.run_once()
    assert state.error is None
    assert state.days_checked > 0
    assert state.meta_matches is False


def test_a_broken_meta_check_still_checks_the_rollup(client, monkeypatch):
    monkeypatch.setattr(reconcile, "_state", reconcile.State())
    monkeypatch.setattr(
        reconcile, "RECONCILE_WITH_META_SQL", reconcile.RECONCILE_WITH_META_SQL.replace("calls_meta m", "calls_metax m")
    )
    state = reconcile.run_once()
    assert state.error is None
    assert state.days_checked > 0
    assert state.mismatched == frozenset()
    assert state.meta_matches is None
    assert state.meta_error == "UndefinedTable (details in the server log)"


def test_diagnostics_shows_rollup_and_meta_problems_together(client, monkeypatch):
    state = reconcile.State(checked_at=datetime.now(UTC), days_checked=790, meta_matches=False)
    monkeypatch.setattr(reconcile, "snapshot", lambda: state)
    monkeypatch.setattr(queries, "_check_rollup", lambda cur: {"ok": False, "message": "calls_daily is stale."})
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert "calls_daily is stale." in status["message"]
    assert "calls_meta" in status["message"]
