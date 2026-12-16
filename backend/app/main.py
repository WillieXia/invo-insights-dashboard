from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import queries
from .filters import Filters, get_filters

app = FastAPI(title="INVO Insights API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/filters")
def filter_options() -> dict:
    return queries.get_filter_options()


@app.get("/api/summary")
def summary(f: Filters = Depends(get_filters)) -> dict:
    return queries.get_summary(f)


@app.get("/api/outcomes-by-source")
def outcomes_by_source(f: Filters = Depends(get_filters)) -> list[dict]:
    return queries.get_outcomes_by_source(f)
