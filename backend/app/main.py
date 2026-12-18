from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from . import db, diagnostics, queries, reconcile
from .db import close_pool, open_pool
from .filters import HOURLY_MAX_WINDOW, Filters, get_filters
from .insights import get_insights
from .schemas import BreakdownRow, Diagnostics, FilterOptions, Health, Insights, SeriesPoint

RETRY_AFTER_SECONDS = "2"


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    reconcile.start()
    try:
        yield
    finally:
        reconcile.stop()
        close_pool()


app = FastAPI(title="INVO Insights API", lifespan=lifespan)


def unavailable(detail: str) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": detail}, headers={"Retry-After": RETRY_AFTER_SECONDS})


@app.exception_handler(PoolTimeout)
def pool_timeout(_: Request, error: PoolTimeout) -> JSONResponse:
    pool = db.pool_state()
    load = f"pool {pool['size']}/{pool['max_size']} open, {pool['available']} free, {pool['waiting']} waiting"
    check = db.probe()
    if check.ok:
        diagnostics.record("pool_busy", "error", f"no free connection after a retry; {load}")
        return unavailable("database is busy, retry shortly")
    diagnostics.record("db_unavailable", "error", f"cannot reach the database ({check.error}); {load}")
    return unavailable("database is unavailable, retry shortly")


@app.exception_handler(psycopg.OperationalError)
def database_error(_: Request, error: psycopg.OperationalError) -> JSONResponse:
    diagnostics.record("db_unavailable", "error", f"query failed: {db.describe(error)}")
    return unavailable("database is unavailable, retry shortly")


@app.middleware("http")
async def track_requests(request: Request, call_next):
    token = diagnostics.current_path.set(request.url.path)
    try:
        response = await call_next(request)
    except Exception as error:
        diagnostics.record("server_error", "error", db.describe(error))
        diagnostics.count_request(request.url.path, 500)
        raise
    finally:
        diagnostics.current_path.reset(token)
    diagnostics.count_request(request.url.path, response.status_code)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/health", response_model=Health)
def health(response: Response) -> dict:
    check = db.probe()
    state = "ok" if check.ok else "unavailable"
    if not check.ok:
        response.status_code = 503
    return {"status": state, "database": state, "latency_ms": check.latency_ms}


@app.get("/api/diagnostics", response_model=Diagnostics)
def diagnostics_report() -> dict:
    check = db.probe()
    events, counters = diagnostics.snapshot()
    now = datetime.now(UTC)
    rollup = (
        queries.get_rollup_status()
        if check.ok
        else {
            **queries.reconciliation_fields(reconcile.snapshot()),
            "ok": False,
            "message": "Not checked: database unreachable.",
        }
    )
    if not check.ok:
        status = "down"
    elif not rollup["ok"] or diagnostics.has_recent_events(events, now):
        status = "degraded"
    else:
        status = "ok"
    names = [
        "requests",
        "failed_requests",
        "retries",
        "retries_recovered",
        "pool_busy",
        "db_unavailable",
        "server_error",
    ]
    history, endpoints = diagnostics.usage_snapshot()
    return {
        "status": status,
        "checked_at": now,
        "started_at": diagnostics.started_at,
        "database": {"ok": check.ok, "latency_ms": check.latency_ms, "error": check.error},
        "rollup": rollup,
        "pool": db.pool_state(),
        "pool_history": history,
        "pool_endpoints": endpoints,
        "counters": {name: counters.get(name, 0) for name in names},
        "events": events,
        "data_quality": _data_quality() if check.ok else None,
    }


def _data_quality() -> dict | None:
    try:
        return queries.get_cached_data_quality()
    except psycopg.Error as error:
        diagnostics.log.warning("could not read the load audit: %s", db.describe(error))
        return None


def _check_granularity(granularity: str, f: Filters) -> None:
    if granularity == "hour" and f.end - f.start > HOURLY_MAX_WINDOW:
        raise HTTPException(status_code=400, detail=f"hourly granularity is limited to {HOURLY_MAX_WINDOW.days} days")


@app.get("/api/filters", response_model=FilterOptions)
def filter_options(include_pseudo: bool = False) -> dict:
    return queries.get_filter_options(include_pseudo)


@app.get("/api/breakdown", response_model=list[BreakdownRow])
def breakdown(by: Literal["source", "office"] = "source", f: Filters = Depends(get_filters)) -> list[dict]:
    return queries.get_breakdown(f, by)


@app.get("/api/series", response_model=list[SeriesPoint])
def series(
    granularity: Literal["hour", "day"] = "day",
    by: Literal["none", "source"] = "none",
    f: Filters = Depends(get_filters),
) -> list[dict]:
    _check_granularity(granularity, f)
    return queries.get_series(f, granularity, by)


@app.get("/api/insights", response_model=Insights)
def insights(f: Filters = Depends(get_filters)) -> dict:
    return get_insights(f)
