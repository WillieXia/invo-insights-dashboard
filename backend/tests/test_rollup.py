import threading
import time
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from app import buckets, queries, reconcile
from app.db import SESSION_OPTIONS, cursor, one
from app.filters import Filters

RANGES = [
    ("2026-08-30T00:00:00", "2026-09-03T00:00:00"),
    ("2026-08-29T07:13:00", "2026-09-02T18:41:09"),
    ("2026-10-10T05:00:00", "2026-10-10T20:00:00"),
    ("2026-10-12T00:00:00", "2026-10-13T00:00:00"),
    ("2026-07-03T11:00:00", "2026-07-09T23:59:59"),
]
FILTERS = [
    {"include_pseudo": False},
    {"include_pseudo": True},
    {"include_pseudo": True, "sources": ("cmp_01", "pseudo_cmp_01", "unattributed")},
    {"include_pseudo": True, "locations": ("loc_01", "loc_03")},
    {"include_pseudo": False, "sources": ("cmp_01",), "locations": ("loc_01",)},
    {"include_pseudo": True, "outcomes": ("booked", "missed")},
    {"include_pseudo": True, "outcomes": ("unknown",)},
]


def _filters(start: str, end: str, extra: dict) -> Filters:
    return Filters(
        start=datetime.fromisoformat(start).replace(tzinfo=UTC),
        end=datetime.fromisoformat(end).replace(tzinfo=UTC),
        include_pseudo=extra.get("include_pseudo", False),
        sources=extra.get("sources", ()),
        locations=extra.get("locations", ()),
        outcomes=extra.get("outcomes", ()),
    )


_scope = queries._scope


def _spy(monkeypatch) -> list[bool]:
    used: list[bool] = []

    def scope(f, rollup):
        used.append(rollup)
        return _scope(f, rollup)

    monkeypatch.setattr(queries, "_scope", scope)
    return used


def _same(a, b):
    if isinstance(a, list):
        assert len(a) == len(b)
        for x, y in zip(a, b, strict=True):
            _same(x, y)
    elif isinstance(a, dict):
        assert a.keys() == b.keys()
        for k in a:
            _same(a[k], b[k])
    elif isinstance(a, float):
        assert a == pytest.approx(b)
    else:
        assert a == b


def _both(monkeypatch, fn, *args):
    used = _spy(monkeypatch)
    fast = fn(*args)
    assert used and all(used)
    monkeypatch.setattr(queries, "_use_rollup", lambda cur, f, wanted: False)
    used.clear()
    slow = fn(*args)
    assert used and not any(used)
    monkeypatch.undo()
    return fast, slow


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_summary_matches_unrolled(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    fast, slow = _both(monkeypatch, queries.get_summary, f)
    _same(fast, slow)


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_sources_and_offices_match_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    for fn in (queries.get_outcomes_by_source, queries.get_offices):
        fast, slow = _both(monkeypatch, fn, f)
        _same(fast, slow)


@pytest.mark.parametrize("start,end", RANGES)
@pytest.mark.parametrize("extra", FILTERS)
def test_daily_series_match_raw(monkeypatch, client, start, end, extra):
    f = _filters(start, end, extra)
    for fn in (queries.get_volume, queries.get_history, queries.get_source_history):
        fast, slow = _both(monkeypatch, fn, f, "day")
        _same(fast, slow)


def test_rollup_totals_equal_calls_totals(client):
    with cursor() as cur:
        cur.execute(
            """
            SELECT p.is_pseudo,
                   (SELECT count(*) FROM calls c WHERE c.is_pseudo = p.is_pseudo) AS calls,
                   (SELECT COALESCE(sum(d.calls), 0) FROM calls_daily d WHERE d.is_pseudo = p.is_pseudo) AS rolled,
                   (SELECT COALESCE(sum(c.revenue_usd), 0) FROM calls c WHERE c.is_pseudo = p.is_pseudo) AS revenue,
                   (SELECT COALESCE(sum(d.revenue), 0) FROM calls_daily d
                    WHERE d.is_pseudo = p.is_pseudo) AS rolled_rev
            FROM (VALUES (false), (true)) p(is_pseudo)
            """
        )
        rows = cur.fetchall()
    for r in rows:
        assert r["calls"] == r["rolled"]
        assert r["revenue"] == r["rolled_rev"]


def test_rollup_status_is_reported_on_diagnostics(client):
    body = client.get("/api/diagnostics").json()
    assert body["rollup"]["ok"] is True
    assert "rollup" in body["rollup"]["message"].lower()


class _Connection:
    def transaction(self):
        return nullcontext()


class _Cursor:
    def __init__(self, rows=None, error=None):
        self.rows = rows
        self.error = error
        self.connection = _Connection()

    def execute(self, *_):
        if self.error:
            raise self.error

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _status(monkeypatch, rows=None, error=None):
    monkeypatch.setattr(queries, "cursor", lambda: _Cursor(rows, error))
    return queries.get_rollup_status()


def test_rollup_status_flags_a_missing_pseudo_rollup(monkeypatch):
    status = _status(
        monkeypatch,
        rows=[
            {"is_pseudo": False, "calls_day": date(2026, 10, 30), "rollup_day": date(2026, 10, 30)},
            {"is_pseudo": True, "calls_day": date(2026, 8, 31), "rollup_day": None},
        ],
    )
    assert status["ok"] is False
    assert "no pseudo rows" in status["message"]


def test_rollup_status_flags_a_stale_rollup(monkeypatch):
    status = _status(
        monkeypatch,
        rows=[
            {"is_pseudo": False, "calls_day": date(2026, 10, 30), "rollup_day": date(2026, 10, 1)},
            {"is_pseudo": True, "calls_day": None, "rollup_day": None},
        ],
    )
    assert status["ok"] is False
    assert "2026-10-01" in status["message"]


def test_rollup_status_reports_database_errors_instead_of_failing(monkeypatch):
    status = _status(monkeypatch, error=psycopg.errors.InsufficientPrivilege("permission denied"))
    assert status["ok"] is False
    assert "Could not check" in status["message"]
    assert "permission denied" not in status["message"]


def test_rollup_status_flags_a_missing_table(monkeypatch):
    status = _status(monkeypatch, error=psycopg.errors.UndefinedTable("no calls_daily"))
    assert status["ok"] is False
    assert "does not exist" in status["message"]


def test_sessions_bucket_days_in_utc(client):
    assert "-c timezone=UTC" in SESSION_OPTIONS
    with cursor() as cur:
        cur.execute("SHOW timezone")
        assert one(cur)["TimeZone"] == "UTC"


@pytest.mark.parametrize("granularity", ("day", "hour"))
def test_unhealthy_rollup_falls_back_to_calls(monkeypatch, client, granularity):
    f = _filters(*RANGES[1], {"include_pseudo": True})
    expected = {
        "summary": queries.get_summary(f),
        "offices": queries.get_offices(f),
        "history": queries.get_history(f, granularity),
    }
    used = _spy(monkeypatch)
    monkeypatch.setattr(queries, "_check_rollup", lambda cur: {"ok": False, "message": "broken"})
    actual = {
        "summary": queries.get_summary(f),
        "offices": queries.get_offices(f),
        "history": queries.get_history(f, granularity),
    }
    assert used and not any(used)
    _same(actual, expected)


def test_unrolled_path_never_reads_the_rollup(client):
    f = _filters(*RANGES[0], {"include_pseudo": True})
    _, base, _ = queries._scope(f, False)
    with cursor() as cur:
        assert "calls_daily" not in base.as_string(cur.connection)


@pytest.mark.parametrize(
    "row,problem",
    [
        ({"calls_day": None, "rollup_day": date(2026, 8, 31)}, "but calls has none"),
        ({"calls_day": date(2026, 8, 30), "rollup_day": date(2026, 8, 31)}, "but calls ends 2026-08-30"),
        ({"calls_day": date(2026, 8, 31), "rollup_day": None}, "has no pseudo rows"),
    ],
)
def test_rollup_status_flags_any_mismatch(monkeypatch, row, problem):
    rows = [
        {"is_pseudo": False, "calls_day": date(2026, 10, 30), "rollup_day": date(2026, 10, 30)},
        {"is_pseudo": True, **row},
    ]
    status = _status(monkeypatch, rows=rows)
    assert status["ok"] is False
    assert problem in status["message"]


def test_failed_check_leaves_the_query_connection_usable(monkeypatch, client):
    monkeypatch.setattr(queries, "ROLLUP_CHECK", "SELECT 1 / 0")
    with cursor() as cur:
        status = queries._check_rollup(cur)
        cur.execute("SELECT 1 AS ok")
        assert one(cur)["ok"] == 1
    assert status["ok"] is False
    assert "Could not check" in status["message"]


def test_rollup_queries_share_one_connection(monkeypatch, client):
    checkouts = []
    real = queries.cursor

    def counting():
        checkouts.append(1)
        return real()

    monkeypatch.setattr(queries, "cursor", counting)
    queries.get_summary(_filters(*RANGES[0], {"include_pseudo": True}))
    assert len(checkouts) == 1


ROLLED_UP = {
    "started_at": "day",
    "campaign_id": "campaign_id",
    "location_id": "location_id",
    "outcome": "outcome",
    "answered": "answered",
    "is_pseudo": "is_pseudo",
    "revenue_usd": "revenue",
    "duration_seconds": "duration_seconds",
}
AGENTS_ONLY = {"agent_id"}
NOT_ROLLED_UP = {
    "call_id",
    "ended_at",
    "caller_number_hash",
    "tracking_number",
    "marketing_channel",
    "updated_at",
    "dq_flag",
}
TRIGGERS = {
    "calls_daily_on_insert",
    "calls_daily_on_delete",
    "calls_daily_on_update",
    "calls_daily_on_truncate",
    "calls_meta_on_insert",
    "calls_meta_on_delete",
    "calls_meta_on_update",
    "calls_meta_on_truncate",
}


def _columns(table: str) -> set[str]:
    with cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
            (table,),
        )
        return {r["column_name"] for r in cur.fetchall()}


def test_every_calls_column_has_a_rollup_decision(client):
    decided = ROLLED_UP.keys() | AGENTS_ONLY | NOT_ROLLED_UP
    undecided = _columns("calls") - decided
    assert not undecided, f"add {sorted(undecided)} to ROLLED_UP or NOT_ROLLED_UP and update calls_daily if rolled up"
    assert not (ROLLED_UP.keys() & NOT_ROLLED_UP) and not (AGENTS_ONLY & (ROLLED_UP.keys() | NOT_ROLLED_UP))
    assert decided == _columns("calls")


def test_rollup_tables_match_the_rolled_up_columns(client):
    every_bucket = set(buckets.HOUR_COLUMNS) | set(buckets.DURATION_COLUMNS) | set(buckets.VALUE_COLUMNS)
    assert _columns("calls_daily") == set(ROLLED_UP.values()) | {"calls"} | every_bucket
    assert _columns("agents_daily") == set(ROLLED_UP.values()) | AGENTS_ONLY | {"calls"} | set(buckets.DURATION_COLUMNS)


def test_database_buckets_match_the_python_buckets(client):
    with cursor() as cur:
        cur.execute("SELECT kind, array_agg(name ORDER BY idx) AS names FROM rollup_buckets() GROUP BY 1")
        names = {r["kind"]: tuple(r["names"]) for r in cur.fetchall()}
        assert names == {
            "hour": buckets.HOUR_COLUMNS,
            "duration": buckets.DURATION_COLUMNS,
            "value": buckets.VALUE_COLUMNS,
        }
        seconds = list(range(1, 2000))
        cur.execute(
            f"SELECT array_agg({buckets.duration_bucket_sql('s')} ORDER BY s) AS b FROM unnest(%s::int[]) s",
            (seconds,),
        )
        assert one(cur)["b"] == [buckets.duration_bucket(s) for s in seconds]
        revenue = [i / 4 for i in range(0, 4800)]
        cur.execute(
            f"SELECT array_agg({buckets.value_bucket_sql('r')} ORDER BY r) AS b FROM unnest(%s::numeric[]) r",
            (revenue,),
        )
        assert one(cur)["b"] == [buckets.value_bucket(r) for r in revenue]


def test_bands_and_value_bins_line_up_with_bucket_edges():
    assert set(queries.DURATION_BANDS) <= set(buckets.DURATION_EDGES)
    assert queries.VALUE_BIN % buckets.VALUE_STEP == 0
    assert buckets.VALUE_EDGES[-1] == 10 * queries.VALUE_BIN


def test_calls_changes_are_mirrored_by_triggers(client):
    with cursor() as cur:
        cur.execute(
            "SELECT t.tgname, t.tgenabled, p.prosecdef, p.proconfig FROM pg_trigger t "
            "JOIN pg_proc p ON p.oid = t.tgfoid WHERE t.tgrelid = 'public.calls'::regclass AND NOT t.tgisinternal"
        )
        rows = {r["tgname"]: r for r in cur.fetchall()}
    assert TRIGGERS <= rows.keys()
    for name in TRIGGERS:
        assert rows[name]["tgenabled"] == "O"
        assert rows[name]["prosecdef"] is True
        assert any(c.startswith("search_path=") for c in rows[name]["proconfig"])


@pytest.mark.parametrize(
    "table,guard",
    [("calls_daily", "calls_daily_guard"), ("agents_daily", "agents_daily_guard"), ("calls_meta", "calls_meta_guard")],
)
def test_direct_rollup_writes_are_guarded(client, table, guard):
    with cursor() as cur:
        cur.execute(
            "SELECT t.tgenabled, t.tgtype, p.prosecdef FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
            "WHERE t.tgrelid = %s::regclass AND t.tgname = %s",
            (f"public.{table}", guard),
        )
        row = one(cur)
    assert row is not None
    assert row["tgenabled"] == "O"
    assert row["prosecdef"] is False
    per_row = 0b0000001
    before = 0b0000010
    insert_delete_update_truncate = 0b0111100
    assert not row["tgtype"] & per_row
    assert row["tgtype"] & before
    assert row["tgtype"] & insert_delete_update_truncate == insert_delete_update_truncate


def _state(**changes) -> reconcile.State:
    return reconcile.State(**{"checked_at": datetime.now(UTC), "days_checked": 790, **changes})


def test_reconciliation_finds_no_drift_in_the_loaded_data(client):
    state = reconcile.run_once()
    assert state.error is None
    assert state.days_checked > 0
    assert state.mismatched == frozenset()


@pytest.mark.parametrize(
    "bad,include_pseudo,clean",
    [
        ((date(2026, 8, 30), True), True, False),
        ((date(2026, 8, 30), True), False, True),
        ((date(2026, 9, 1), False), False, False),
        ((date(2026, 9, 2), False), True, True),
        ((date(2026, 8, 29), True), True, True),
    ],
)
def test_range_is_clean_only_without_mismatches_inside(monkeypatch, bad, include_pseudo, clean):
    monkeypatch.setattr(reconcile, "snapshot", lambda: _state(mismatched=frozenset({bad})))
    start = datetime(2026, 8, 30, tzinfo=UTC)
    end = datetime(2026, 9, 2, tzinfo=UTC)
    assert reconcile.range_is_clean(start, end, include_pseudo) is clean


def test_stale_or_missing_reconciliation_is_not_trusted(monkeypatch):
    start = datetime(2026, 8, 30, tzinfo=UTC)
    end = datetime(2026, 9, 2, tzinfo=UTC)
    monkeypatch.setattr(reconcile, "snapshot", lambda: reconcile.State())
    assert not reconcile.range_is_clean(start, end, True)
    old = datetime.now(UTC) - timedelta(seconds=4 * reconcile.interval_seconds())
    monkeypatch.setattr(reconcile, "snapshot", lambda: _state(checked_at=old))
    assert not reconcile.range_is_clean(start, end, True)


@pytest.mark.parametrize("inside,expected", [(True, False), (False, True)])
def test_mismatched_days_switch_only_their_ranges_to_calls(monkeypatch, client, inside, expected):
    f = _filters(*RANGES[0], {"include_pseudo": True})
    bad = date(2026, 8, 31) if inside else date(2026, 7, 1)
    monkeypatch.setattr(reconcile, "snapshot", lambda: _state(mismatched=frozenset({(bad, True)})))
    used = _spy(monkeypatch)
    queries.get_summary(f)
    assert used == [expected]


def test_diagnostics_report_mismatched_days(monkeypatch, client):
    bad = frozenset({(date(2026, 8, 31), True), (date(2026, 8, 30), False)})
    monkeypatch.setattr(reconcile, "snapshot", lambda: _state(mismatched=bad))
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert status["mismatched_days"] == [date(2026, 8, 30), date(2026, 8, 31)]
    assert "2 days" in status["message"]


def test_first_check_in_progress_is_not_reported_as_degraded(monkeypatch, client):
    monkeypatch.setattr(reconcile, "snapshot", lambda: reconcile.State())
    status = queries.get_rollup_status()
    assert status["ok"] is True
    assert "First full check" in status["message"]
    monkeypatch.setattr(
        queries, "_check_rollup", lambda cur: {"ok": False, "message": "calls_daily has no pseudo rows"}
    )
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert "no pseudo rows" in status["message"]
    f = _filters(*RANGES[0], {"include_pseudo": True})
    used = _spy(monkeypatch)
    queries.get_summary(f)
    assert used == [False]


def test_diagnostics_report_a_missing_reconciliation(monkeypatch, client):
    monkeypatch.setattr(reconcile, "snapshot", lambda: reconcile.State(error="timeout"))
    status = queries.get_rollup_status()
    assert status["ok"] is False
    assert "No recent full check" in status["message"]
    assert "timeout" in status["message"]


def test_reconciliation_survives_unexpected_errors(monkeypatch):
    stop = threading.Event()
    calls = []

    def boom():
        calls.append(1)
        stop.set()
        raise RuntimeError("unexpected")

    monkeypatch.setattr(reconcile, "run_once", boom)
    monkeypatch.setattr(reconcile, "_state", reconcile.State())
    reconcile._loop(stop)
    assert calls == [1]
    assert reconcile.snapshot().error == "RuntimeError (details in the server log)"


def test_database_errors_are_not_shown_verbatim(monkeypatch, client):
    monkeypatch.setattr(reconcile, "_state", reconcile.State())
    monkeypatch.setattr(reconcile, "RECONCILE_WITH_META_SQL", "SELECT secret_column FROM no_such_table")
    monkeypatch.setattr(reconcile, "RECONCILE_SQL", "SELECT secret_column FROM no_such_table")
    state = reconcile.run_once()
    assert state.error == "UndefinedTable (details in the server log)"
    assert "no_such_table" not in state.error


def test_stop_cancels_a_running_reconciliation(monkeypatch, client):
    monkeypatch.setattr(reconcile, "_state", reconcile.State())
    monkeypatch.setattr(reconcile, "RECONCILE_WITH_META_SQL", "SELECT pg_sleep(60)")
    runner = threading.Thread(target=reconcile.run_once)
    runner.start()
    deadline = time.monotonic() + 5
    while reconcile._active is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert reconcile._active is not None
    monkeypatch.setattr(reconcile, "_stop", threading.Event())
    monkeypatch.setattr(reconcile, "_thread", runner)
    started = time.monotonic()
    reconcile.stop()
    assert not runner.is_alive()
    assert time.monotonic() - started < 10
    assert reconcile.snapshot().error == "QueryCanceled (details in the server log)"
    assert reconcile._active is None


@pytest.mark.parametrize(
    "raw,expected", [(None, 1800.0), ("30", 30.0), ("abc", 1800.0), ("0", 1800.0), ("-5", 1800.0), ("nan", 1800.0)]
)
def test_reconcile_interval_falls_back_on_bad_values(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("ROLLUP_RECONCILE_SECONDS", raising=False)
    else:
        monkeypatch.setenv("ROLLUP_RECONCILE_SECONDS", raw)
    assert reconcile.interval_seconds() == expected
