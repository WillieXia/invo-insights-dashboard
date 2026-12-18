# invo-insights-dashboard

An inbound call dashboard for a marketing manager. It shows which marketing sources bring in the calls that matter, how those calls turn out, and what the ad spend returns (ROAS).
- **Tabs:** Dashboard, Insights and Diagnostics.
- **Filters:** date, source, office and outcome. They are kept in the URL, so any view can be shared.
- **Stack:** runs locally on Postgres 18, FastAPI and React.

**AI spend:** about $230 in Claude usage.

![Dashboard front page](docs/dashboard.png)

Tech stack diagram: `docs/tech-stack.svg`. More diagrams in `docs/diagrams/`: `load-data-flow.svg` (how a load fills each table), `request-flow.svg` (what a filter change requests), and one diagram per pull request.

## In scope
- **Volume:** 5,000–10,000 calls a day.
- **Pseudo data:** two years of synthetic calls, 7.9M in total, so every view is tested at production scale. Real calls are kept separate (`is_pseudo`), and a switch in the UI hides the pseudo data.
- **Hourly views:** ranges of up to 31 days; longer ranges are daily.

## Out of scope
- **Multiple users:** the design assumes one user; scaling to many would mostly mean more caching.
- **Authentication and security:** sso, sql injections, rate limiting.
- **Hosting:** it runs locally.

# High Level Key Tradeoffs
- **Speed over exactness on long ranges:**
  - Ranges over 30 days read daily rollups instead of every call, cutting the rows read by orders of magnitude. A 1-year view went from timing out to about 7 s.
  - Totals, rates and charts stay exact. Percentiles and medians are estimated within buckets (±2.5–15 s for call length, ±$12.50 for booking value). With thousands of calls per range the difference is negligible, and these numbers are marked "≈ estimated".
- **Slower writes for always-current reads:** triggers update the rollups in the same transaction as every write to `calls`. Writes are about 10% slower and deletes about 85% slower, which suits a read-heavy dashboard loaded in batches.
- **Slower loads for fast caller history:** each load rebuilds `call_journey` (2–5 min on 7.9M calls), so follow-up and journey charts read one table instead of searching every caller's history. Between a write and the next rebuild, those charts show "updating" rather than running a slow live query.
- **Estimated ad spend:** the data has budgets, not billed spend, so spend is the daily budget × active time. ROAS and cost per booking are only as accurate as that estimate, and they are labelled as estimates.
- **In-memory cache over shared infrastructure:**
  - Repeat Insights views come from API memory (about 0.06 s instead of 6 s), with no Redis to run.
  - Each API worker keeps its own copy, and a write that bypasses the triggers can be served stale for up to 30 minutes.

## What I'd do differently with more time
- **More realistic pseudo data:** data was generated improperly with Haiku. Created data based on existing trends causing unrealistic trends.
- **Find ways to optimize writes:** partitioned loading per hourly trigger.
- **Precompute the presets:** compute the 30-day, 90-day, 6-month and 1-year views right after each load.
- **Split Insights:** run its sections as several Postgres queries in parallel, instead of one large one.
- **Tune Postgres on a real server:**
  - raise `work_mem` from 4 MB to 32 MB for sorting;
  - raise `shared_buffers` to about 2 GB.
- **Handle out of Scope Items**

## Start the stack
Prerequisites: PostgreSQL 18 with `psql` on `PATH`, Python 3.12, Node 24, PowerShell.

1. **Configure:**
   - Copy `.env.example` to `.env` and set `PGPASSWORD` (admin).
   - Set a password for `pipeline_role` with `ALTER ROLE pipeline_role PASSWORD '...'` and put it in `PIPELINE_PASSWORD`.
   - Put the CSVs in `data/` (git-ignored).
2. **Load:**
   - Run `scripts/load.ps1`. It applies the schema, loads the data, and builds the rollups and caller history.
   - Add `-Pseudo` to include synthetic history.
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
- Backend: `python -m pytest` in `backend/`.
- Frontend: `npm run build` and `npm test` in `frontend/`.



# Detailed Design Decisions:
## Database design decisions
- **Raw, then clean:**
  - CSVs land unchanged in `raw.*` tables. The load dedupes them, types them and flags bad rows into the production `calls`, `campaigns` and `locations`.
  - It runs in one transaction, so a failed load leaves the old data in place.
  - Allows for modularity
- **Daily rollups:**
  - `calls_daily` and `agents_daily` hold one row per day and group, with counts per hour, call-length bucket and booking-value bucket. Separating out `agents_daily` significantly reduces `calls_daily` read.
  - Long ranges read days instead of calls, which cuts the rows each query reads.
  - Rolling up further to hourly gained almost nothing.
- **Triggers keep the rollups in step:**
  - Every write to `calls` updates the rollups in the same transaction.
  - The trade-off is about 10% slower writes and 85% slower deletes. That's fine for a read-heavy dashboard with batch loads.
- **`calls_meta`:** a one-row table of filter ranges and counts, updated in the same transaction as each load.

## Database and data optimizations
- **Reconciliation:**
  - Every 30 minutes, a background check compares the rollups with `calls`. It catches drift from writes outside the triggers.
  - Ranges touching a mismatched day read `calls` directly, and the result shows on the Diagnostics tab.
- **Insights in one query:**
  - Insights runs as one SQL statement over a materialized filtered set (a `MATERIALIZED` CTE), not a temp table.
  - Temp tables can't be created on read-only replicas, for example on AWS, so this keeps the option to scale reads.
- **Exact where possible:**
  - Ranges up to 30 days are exact.
  - Longer ranges read the rollups, with percentiles estimated within buckets and marked "≈ estimated".
  - A 1-year view went from timing out to about 7 s.
- **Precomputed caller history:** each load rebuilds `call_journey`, so follow-up and journey charts read one table in one pass.
- **In progress ([#47](https://github.com/WillieXia/invo-insights-dashboard/pull/47)):** hourly loads that append the new rows and update every aggregate, instead of reloading everything.

## Data and business decisions
- **ROAS as the headline:** revenue and return per source matter more to a marketing manager than raw call counts.
- **Estimated spend:**
  - The data has budgets but no billed spend, so spend is the campaign's daily budget × its active time in the range.
  - Spend is split by actual call movement during the day.
  - It is labelled as an estimate everywhere it appears.
- **One chart per story:**
  - I first generated many dialog boxes that opened expanded graphs on click. It became too much context switching.
  - Instead, each section tells one story in a single chart, with the outcomes overlaid.
- **Only 14 sources:** sorting and picking the top campaigns happens in the browser.

## Developer experience decisions
- **Diagnostics tab:** shows API and database health, connection-pool usage per endpoint, rollup checks and the load audit.
- **CI on every pull request:** loads Postgres twice to catch database conflicts, runs the API tests, linters and type checks, and checks the frontend build.
- **Risk agent on every PR:**
  - A Claude review rates each PR Low, Medium or High, and High blocks the merge until a person approves.
  - A few PRs came back High; I sent the findings back to the coding agent until they reached Medium.
  - I reviewed every Medium PR and tracked follow-ups (for example auth) in a backlog.

## Data load decisions
- **Simple response cache:**
  - Insights responses are kept in API memory, keyed on the filters and the data version.
  - A repeat 6-month view takes about 0.06 s instead of 6 s.
  - Any load invalidates the cache, and entries expire after 30 minutes.
