from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from . import queries
from .db import close_pool, open_pool
from .filters import HOURLY_MAX_WINDOW, Filters, get_filters
from .schemas import CallRow, FilterOptions, Health, SourceOutcomes, Summary, VolumePoint

RETRY_AFTER_SECONDS = "2"


@asynccontextmanager
async def lifespan(_: FastAPI):
    open_pool()
    yield
    close_pool()


app = FastAPI(title="INVO Insights API", lifespan=lifespan)


@app.exception_handler(PoolTimeout)
async def pool_exhausted(_: Request, __: PoolTimeout) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "database is busy, retry shortly"},
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/health", response_model=Health)
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/filters", response_model=FilterOptions)
def filter_options(include_pseudo: bool = False) -> dict:
    return queries.get_filter_options(include_pseudo)


@app.get("/api/summary", response_model=Summary)
def summary(f: Filters = Depends(get_filters)) -> dict:
    return queries.get_summary(f)


@app.get("/api/outcomes-by-source", response_model=list[SourceOutcomes])
def outcomes_by_source(f: Filters = Depends(get_filters)) -> list[dict]:
    return queries.get_outcomes_by_source(f)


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
