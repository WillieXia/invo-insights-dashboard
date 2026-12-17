from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from . import db, diagnostics, queries, reconcile
from .db import close_pool, open_pool
from .filters import HOURLY_MAX_WINDOW, Filters, get_filters
from .schemas import (
    CallRow,
    DataQuality,
    Diagnostics,
    FilterOptions,
    Health,
    HistoryPoint,
    Insights,
    OfficeMetrics,
    SourceHistoryPoint,
    SourceOutcomes,
    Summary,
    VolumePoint,
)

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
    }


@app.get("/api/filters", response_model=FilterOptions)
def filter_options(include_pseudo: bool = False) -> dict:
    return queries.get_filter_options(include_pseudo)


@app.get("/api/summary", response_model=Summary)
def summary(f: Filters = Depends(get_filters)) -> dict:
    return queries.get_summary(f)


@app.get("/api/outcomes-by-source", response_model=list[SourceOutcomes])
def outcomes_by_source(f: Filters = Depends(get_filters)) -> list[dict]:
    return queries.get_outcomes_by_source(f)


@app.get("/api/history", response_model=list[HistoryPoint])
def history(
    granularity: Literal["hour", "day"] = "day",
    f: Filters = Depends(get_filters),
) -> list[dict]:
    if granularity == "hour" and f.end - f.start > HOURLY_MAX_WINDOW:
        raise HTTPException(status_code=400, detail=f"hourly granularity is limited to {HOURLY_MAX_WINDOW.days} days")
    return queries.get_history(f, granularity)


@app.get("/api/source-history", response_model=list[SourceHistoryPoint])
def source_history(
    granularity: Literal["hour", "day"] = "day",
    f: Filters = Depends(get_filters),
) -> list[dict]:
    if granularity == "hour" and f.end - f.start > HOURLY_MAX_WINDOW:
        raise HTTPException(status_code=400, detail=f"hourly granularity is limited to {HOURLY_MAX_WINDOW.days} days")
    return queries.get_source_history(f, granularity)


@app.get("/api/insights", response_model=Insights)
def insights(f: Filters = Depends(get_filters)) -> dict:
    return queries.get_insights(f)


@app.get("/api/data-quality", response_model=DataQuality)
def data_quality() -> dict:
    return queries.get_data_quality()


@app.get("/api/offices", response_model=list[OfficeMetrics])
def offices(f: Filters = Depends(get_filters)) -> list[dict]:
    return queries.get_offices(f)


@app.get("/api/volume", response_model=list[VolumePoint])
def volume(
    granularity: Literal["hour", "day"] = "day",
    f: Filters = Depends(get_filters),
) -> list[dict]:
    if granularity == "hour" and f.end - f.start > HOURLY_MAX_WINDOW:
        raise HTTPException(status_code=400, detail=f"hourly granularity is limited to {HOURLY_MAX_WINDOW.days} days")
    return queries.get_volume(f, granularity)


@app.get("/api/calls", response_model=list[CallRow])
def calls(
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    before_id: str | None = Query(None, max_length=64),
    f: Filters = Depends(get_filters),
) -> list[dict]:
    return queries.get_recent_calls(f, limit, before, before_id)
