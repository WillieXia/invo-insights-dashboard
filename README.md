# invo-insights-dashboard

An inbound call dashboard for a marketing manager. It shows which marketing sources bring in the calls that matter, how those calls turn out, and what the ad spend returns. It runs locally on Postgres 18, FastAPI and React.

## What the website shows
- **Dashboard tab:**
  - Booked revenue and revenue per call, with the top sources by ROAS
  - The call funnel (received → answered → booked or qualified), compared with the prior period
  - Calls by outcome over time, hourly or daily
  - Ad spend, cost per lead call, cost per booking and ROAS
  - Return by source
  - A US map of offices with each office's results
- **Insights tab:**
  - Answer rate by local hour and weekday
  - Call length by outcome
  - Source quality and open leads
  - Agent comparison
  - Missed-call and voicemail follow-up
  - Caller journeys to a booking
  - New vs returning callers
  - Booking value
- **Diagnostics tab:** API and database health, connection pool usage, rollup checks, load audit and recent errors.
- **Filters:**
  - Date range (presets or custom), source, office and outcome. They are kept in the URL, so any view can be shared.
  - A switch adds two years of synthetic "pseudo" history for stress testing. It is on by default; `?pseudo=0` shows real calls only.

Spend is estimated from campaign daily budgets, because the data has no billed spend. "Now" is the latest call in the data, not the wall clock.

## Tech stack
![Tech stack](docs/tech-stack.svg)

- **Database:** PostgreSQL 18.
  - Raw CSVs land as text in `raw.*` and are cleaned into typed `calls`, `campaigns` and `locations`.
  - A pipeline role loads data. The API connects as a read-only role that cannot see the raw tables.
- **API:** FastAPI with a psycopg 3 connection pool.
  - SQL is built from parameterized `psycopg.sql` parts.
  - Responses are typed with Pydantic, and the frontend's TypeScript types are generated from them.
- **Frontend:** React 19, TypeScript, Vite and Recharts, with d3-geo for the office map.
- **CI (GitHub Actions):**
  - Postgres load and API tests, Ruff, Pyright, Biome and frontend tests.
  - CodeQL, gitleaks and dependency audits.
  - A Claude risk review on each pull request. A High rating needs a person to add the `risk-accepted` label before merging.

## How it stays fast
The full dataset is 7.9M calls, and every view answers in seconds:
- **Daily rollups:**
  - `calls_daily` and `agents_daily` hold one row per day and group, with counts per UTC hour, call-length bucket and booking-value bucket.
  - Long ranges read these rows for whole days and only read raw calls for the partial first and last day. Their cost grows with the number of days, not the number of calls.
- **Kept current by triggers:**
  - Triggers on `calls` update the rollups and `calls_meta` (filter ranges and counts) in the same transaction as every write.
  - Guard triggers block every other write to them.
- **Checked against the source:**
  - A background check compares the rollups with `calls` every 30 minutes.
  - Any range that touches a mismatched day, or any range when there is no recent passing check, reads `calls` directly. That is slower, but always correct.
- **Exact where possible, estimated where not:**
  - Insights ranges over 30 days read the rollups. Totals, rates and charts stay exact.
  - Percentiles and medians are interpolated within buckets (±2.5 s to ±15 s for call length, ±$12.50 for booking value) and marked "≈ estimated".
- **Precomputed caller history:** each load rebuilds `call_journey`. It holds the follow-up and journey facts for every call, so Insights reads them in one pass instead of searching each caller's history per request.
- **One query per view:** Insights computes every section in a single statement over one materialized filtered set.
- **Caches and indexes:**
  - The filter options are cached until the data's version changes.
  - Insights responses are kept in API memory (the 200 most recent), keyed on the filters, the data version and the caller-history build. A repeat 6-month view takes about 0.06 s instead of 6 s, the next load or any data change invalidates every entry, and entries expire after 30 minutes regardless.
  - Composite indexes on `(filter column, started_at)` cover the filtered reads.
- **Resilience:**
  - A busy connection pool is retried once, then returns a clear `503`.
  - Insights requests stop after 20 seconds instead of tying up the pool.

## Start the stack
Prerequisites: PostgreSQL 18 with `psql` on `PATH`, Python 3.12, Node 24, PowerShell.

1. **Configure:**
   - Copy `.env.example` to `.env` and set `PGPASSWORD` (admin).
   - Set a password for `pipeline_role` with `ALTER ROLE pipeline_role PASSWORD '...'` and put it in `PIPELINE_PASSWORD`.
   - Put the CSVs in `data/` (git-ignored).
2. **Load:**
   - Run `scripts/load.ps1`. It applies the schema, loads the data, and builds the rollups and caller history.
   - Add `-Pseudo` to include synthetic history, or use `-PseudoOnly`.
3. **Indexes and API login:**
   - As the admin, run `sql/03_indexes.sql` and `sql/04_dashboard_login.sql`, then set a password for `dashboard_role`.
   - Copy `backend/.env.example` to `backend/.env` and fill in `DATABASE_URL`.
4. **API:** from `backend/`, run these:
   ```
   python -m venv .venv
   .venv/Scripts/pip install -r requirements.txt
   .venv/Scripts/uvicorn app.main:app --port 8000
   ```
5. **Dashboard:** from `frontend/`, run `npm install` and then `npm run dev`. Open http://localhost:5173 (`/api` is proxied to port 8000).

Tests:
- Backend: `python -m pytest` in `backend/`, against a loaded database.
- Frontend: `npm run build` and `npm test` in `frontend/`.

## Repo layout
- `sql/`: schema, triggers, loads, rollup and caller-history rebuilds, indexes, logins
- `scripts/`: `load.ps1`, the pseudo data and fixture generators, and the CI checks in `ci/`
- `backend/app/`: `queries.py` (overview), `insights.py`, `reconcile.py` (rollup checks), `diagnostics.py`
- `frontend/src/`: the React app
- `docs/`: `tech-stack.svg`, design concepts, and in `diagrams/`: `load-data-flow.svg` (how a load fills each table), `request-flow.svg` (what a filter change requests) and one diagram per pull request
