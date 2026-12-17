# invo-insights-dashboard

Inbound call insights for a marketing manager: which marketing sources bring in the calls that matter, how calls turn out, and how volume moves over time. Postgres 18, FastAPI and React, running locally.

## What the dashboard shows
- **Headline:** booked revenue, booked revenue per call (with a hover showing the formula), and the top five sources with ROAS.
- **Call funnel:** calls received → answered → booked or qualified, not booked. Click a step to see its share by source as a donut next to each source's trend over the range. Each step is compared with the same number of days just before the range (for example, "vs prior 7 days"). When the range ends on the latest, partial day, both windows stop at the latest call's time of day, so the partial day is compared with the same hours of the matching prior day. If the prior window starts before the loaded data, the card shows "No prior data"
- **Calls by outcome:** calls per day or hour with one line per outcome and a 7-day or 24-hour moving average; drag to zoom, or switch to a by-source view of outcomes per marketing source
- **Ad spend & return:** estimated ad spend, ad cost per lead call, ad cost per booking and ROAS, each with prior-period change and a click-to-expand history
- **Return by source:** spend, revenue, ROAS and costs per source, with hover definitions
- **Offices:** a table ranked by booked revenue with spend, ROAS, cost per booking, calls, answer and booking rates and agents
- **Hourly / daily toggle:** next to the filters; hourly is available for ranges up to 31 days and applies to every time chart
- **Filters:** date range (last 7 days, 30 days, 3 months, 6 months, 1 year, or custom), marketing source, office and outcome. The filters are kept in the URL, so a view can be shared
- **Refresh:** automatic every hour, plus a Refresh button
- **Pseudo data switch:** adds two years of synthetic history for testing (see Pseudo data). It is off by default
- **Insights tab:** call length by outcome, answer rate by hour and weekday, source quality, agent comparison, caller follow-up and journeys, and booking value, all following the same filters
- **Diagnostics tab:** database status, connection pool, retries and failed requests (see Reliability and diagnostics)

All times are UTC. "Now" is the latest call in the data, not the wall clock, so presets count back from the newest call.

## Architecture
![Tech stack](docs/tech-stack.svg)

- **Database (Postgres 18):** `raw.*` tables hold the CSVs as text, exactly as received. `calls`, `campaigns` and `locations` hold the cleaned, typed rows the dashboard reads
- **API (FastAPI, psycopg 3):** read-only endpoints on a connection pool, with SQL built from `psycopg.sql` parts and parameters, never string formatting. Responses are typed with Pydantic, and the frontend's TypeScript types are generated from them
- **Frontend (Vite, React, TypeScript, Recharts):** one page. In development, `/api` is proxied to the API on port 8000

### Roles
| Role | Used by | Can do |
|---|---|---|
| admin | `scripts/load.ps1` schema step | create and change tables |
| `pipeline_role` | the load | read, insert, delete and truncate rows; no updates, no new tables, no server files |
| `dashboard_role` | the API | read the clean tables only; no access to `raw`, every session read-only |

## How data gets in
`scripts/load.ps1` reads `.env`, applies `sql/01_schema.sql` as the admin, then runs `sql/02_load.sql` as `pipeline_role` in one transaction:
1. Truncate the raw and clean tables
2. `\copy` the three CSVs from `data/` into `raw.*` unchanged
3. Insert into the clean tables, casting types, keeping only the newest version of each call (by `updated_at`), and setting `dq_flag` to `missing_campaign` or `answered_no_outcome`

If any step fails, the whole load rolls back and the previous data stays. `data/` is git-ignored and never committed.

## API
| Endpoint | Returns |
|---|---|
| `GET /api/health` | `200` when the database answers a `SELECT 1`, `503` when it doesn't |
| `GET /api/diagnostics` | status, database check, pool state, counters and recent events |
| `GET /api/filters` | sources, offices, outcomes, first and last call, maximum range, where real data starts, whether pseudo data exists |
| `GET /api/summary` | calls, answered, answer rate, bookings, qualified leads, booking rate, revenue, revenue per call |
| `GET /api/outcomes-by-source` | outcome counts, revenue and estimated ad spend per marketing source; spend ignores the outcome filter, so a paid source with no matching calls is still listed with zero counts |
| `GET /api/volume?granularity=day\|hour` | calls, answered and each outcome's count per bucket; hourly is limited to 31 days |
| `GET /api/history?granularity=day\|hour` | per-bucket calls, outcomes, revenue, paid calls, paid bookings, paid revenue and estimated spend |
| `GET /api/source-history?granularity=day\|hour` | per-bucket calls, answered, booked and qualified leads for each source |
| `GET /api/insights` | every Insights-tab chart in one response: duration spread and bands, source quality, answer rate by local hour and weekday, missed-call and voicemail follow-up, caller journeys, new vs returning callers, booking value and agents |
| `GET /api/data-quality` | the audit written at load time (rows read, duplicates dropped, flagged rows) plus flagged rows by source |
| `GET /api/offices` | per-office calls, answered, booked, qualified, missed, revenue, allocated spend and agents |
| `GET /api/calls?limit=&before=&before_id=` | recent calls, newest first; page with the last row's `started_at` and `call_id` |

Shared filters: `from` and `to` (a date-only `to` includes that whole day), `source` (campaign id, repeatable; `unattributed` for calls with no campaign), `location` (office id, repeatable), `outcome` (repeatable) and `include_pseudo`. Ranges are limited to 1,096 days. Bad input returns `400` or `422` and never reaches SQL.

### Ad spend
The data has campaign budgets, not billed spend, so spend is an estimate: each campaign's `daily_budget_usd` × its active time in the range, from the start of its first call day to the end of its last call day, cut off at the range end and at the latest call in the data, so a partial last day is billed only for the hours elapsed. Hourly and daily history split that spend by each bucket's overlap with the active time. Spend is split across offices by each office's share of that campaign's calls; an office filter keeps only the selected offices' share, and the outcome filter never changes spend. Ad cost per lead call = spend ÷ calls from paid campaigns; ad cost per booking = spend ÷ paid bookings; ROAS = paid revenue ÷ spend.

## Setup
1. Copy `.env.example` to `.env` and set `PGPASSWORD` (admin, used only for schema setup). Set a password for `pipeline_role` with `ALTER ROLE pipeline_role PASSWORD '...'` as the admin, put it in `PIPELINE_PASSWORD`, put the CSVs in `data/`, then run `scripts/load.ps1`
2. As the admin, run `sql/03_indexes.sql`, `sql/04_dashboard_login.sql` and `sql/05_filter_indexes.sql`. Set a password for `dashboard_role`, then copy `backend/.env.example` to `backend/.env` and fill in `DATABASE_URL`
3. Backend: `python -m venv backend/.venv`, install `backend/requirements.txt`, then run `uvicorn app.main:app --port 8000` from `backend/`
4. Frontend: run `npm install` and then `npm run dev` from `frontend/`, and open http://localhost:5173

`psql` must be on `PATH` for the load script. The pool size and timeout come from `DB_POOL_MIN`, `DB_POOL_MAX` and `DB_POOL_TIMEOUT` in `backend/.env`.

## Pseudo data
Run `scripts/load.ps1 -Pseudo` (real load plus pseudo) or `scripts/load.ps1 -PseudoOnly` (regenerate and reload only the pseudo rows) to test with two years of history.

`scripts/gen_pseudo.py` reads `data/*.csv` and learns the real mix of sources, offices, outcomes, hours, durations and revenue. It then writes 730 days of calls before the first real call into the git-ignored `pseudo/`:
- It reuses the real campaign and office ids
- It adds pseudo-only sources and offices that phase out before the real data starts
- It targets 10,000 calls a day on average, with each day between 1,000 and 15,000. Weekends are much quieter, quarter-end weeks and seasonal peaks run higher, and daily totals are randomized around that pattern
- Offices keep their real shares, so the busiest regions naturally get the most calls. Outcomes, answer rates and booking rates vary day to day and by source
- Phase-outs change the channel and office mix, not the total call volume
- It adds dated anomalies: an outage, paused ads, a tracking misconfiguration, a pricing change, promo and storm surges, a staffing shortage and holidays
- Use `-PseudoDailyCalls <n>` to change the daily average (CI uses 300 to keep the generated data small)

The output is the same every run for a given seed. Generation streams one day at a time, so memory stays low even at full volume.

Pseudo rows sit in the same tables with `is_pseudo = true` on `calls`, `campaigns` and `locations`. Every endpoint leaves them out unless `include_pseudo=true`. When the switch is on, the dashboard shows:
- a banner
- a "Real data starts" line on the volume chart
- a Pseudo tag in the call feed

A real reload (`scripts/load.ps1` without a pseudo flag) truncates everything, pseudo rows included.

## Reliability and diagnostics
- **Retry:** if the API can't get a database connection, it waits half a second and tries once more. Each retry is recorded as a warning
- **Clear errors:** if the retry also fails, the API checks the database directly. It returns `503 database is busy` when the database answers but the pool is full, or `503 database is unavailable` when it can't connect. A connection lost mid-query also returns `503 unavailable`. Each case is logged with the pool's load
- **Diagnostics tab:**
  - shows the result of `/api/diagnostics`: ok, degraded (any problem in the last 15 minutes) or down
  - shows database latency, pool usage, counters, and the last 200 events with time, path and message
  - lists failed requests seen by this browser
  - Events are kept in the API's memory and reset when it restarts

## Tests
- Backend: `python -m pytest` from `backend/`, with the database loaded. Tests compute their expected values from the database, so they pass on the real data, the CI fixture and pseudo data
- Frontend: `npm run build` and `npm test` from `frontend/`
- `scripts/ci/`: run `python -m unittest` there to test the repo checks, the risk script and the pseudo generator

## CI
Every pull request runs `.github/workflows/ci.yml`:
- **Repo hygiene:** no data, secrets or code comments; gitleaks
- **Database and API tests:** on Postgres 18, with the generated fixture plus pseudo data, each loaded twice
- **Backend:** ruff, pyright and pip-audit
- **Frontend:** biome, tsc, vite build, tests and npm audit

`All checks passed` and `Risk gate` must both pass before a merge into `main`.

CodeQL and Dependabot run alongside. `.github/workflows/pr-risk.yml` adds a Claude risk rating (Low, Medium or High) to each PR description. A High rating blocks the merge until a person adds the `risk-accepted` label.

## Docs
- `docs/tech-stack.svg`: the stack and data flow
- `docs/design-concepts/`: the dashboard design concepts
- `docs/diagrams/`: one component diagram per pull request

## Layout
- `sql/`: schema, load, pseudo load, indexes, logins
- `scripts/`: `load.ps1`, `gen_pseudo.py`, `gen_fixture.py`, and the CI scripts in `ci/`
- `backend/`: FastAPI app (`app/`), pytest suite (`tests/`), TypeScript type generator (`scripts/`)
- `frontend/`: the React dashboard (`src/`) and its tests (`tests/`)

## Load audit

Each real load (`sql/02_load.sql`) ends by running `sql/02_load_audit.sql` in its own transaction after the data commits, so an audit failure cannot roll back a load. It rewrites the `load_audit` table with what the load read, dropped and flagged. The Diagnostics tab shows it, so rows that were filtered out are evaluated at ingest rather than re-derived later. The Diagnostics tab also charts connection-pool usage per minute and lists which endpoints held connections.

## Insights tab

The Insights tab follows the same filters as the Overview. Hour and weekday use each office's local time; caller-based charts link calls by `caller_number_hash` across the whole history, while the filters choose which calls start each journey. Follow-up windows are 24 hours and 7 days, and only calls at least 7 days older than the latest call are counted, so every call has had its full window. A caller's journey starts from their first booking ever, and only counts if that booking matches the filters. The qualified-not-booked pool counts callers whose qualified call was not followed by a booking.
