# invo-insights-dashboard

Inbound call insights for a marketing manager: which marketing sources bring in the calls that matter, how calls turn out, and how volume moves over time. Postgres 18, FastAPI and React, running locally.

## What the dashboard shows
- **Headline:** booked revenue, booked revenue per call (with a hover showing the formula), and the top five sources with ROAS.
- **Call funnel:** calls received → answered → booked or qualified, not booked. Click a step to see its share by source as a donut next to each source's trend over the range. Each step is compared with the same number of days just before the range (for example, "vs prior 7 days"). When the range ends on the latest, partial day, both windows stop at the latest call's time of day, so the partial day is compared with the same hours of the matching prior day. If the prior window starts before the loaded data, the card shows "No prior data"
- **Calls by outcome:** calls per day or hour with one line per outcome and a 7-day or 24-hour moving average; drag to zoom, or switch to a by-source view of outcomes per marketing source
- **Ad spend & return:** estimated ad spend, ad cost per lead call, ad cost per booking and ROAS, each with prior-period change and a click-to-expand history
- **Return by source:** spend, revenue, ROAS and costs per source, with hover definitions
- **Offices:** a full-width US map with a labelled pin per office at an illustrative city; hover or focus a pin for revenue, spend, ROAS, cost per booking, calls, answer and booking rates and agents
- **Hourly / daily toggle:** next to the filters; hourly is available for ranges up to 31 days and applies to every time chart
- **Filters:** date range (last 7 days, 30 days, 3 months, 6 months, 1 year, or custom), marketing source, office and outcome. The filters are kept in the URL, so a view can be shared
- **Refresh:** automatic every hour, plus a Refresh button
- **Pseudo data switch:** adds two years of synthetic history for testing (see Pseudo data). It is on by default; turn it off (`?pseudo=0`) to see real calls only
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
| `pipeline_role` | the load | read, insert, delete and truncate rows, and maintain (analyze) `call_journey` after rebuilding it; no updates, no new tables, no server files |
| `dashboard_role` | the API | read the clean tables only; no access to `raw`, every session read-only |

## How data gets in
`scripts/load.ps1` reads `.env`, applies `sql/01_schema.sql` as the admin in one transaction (so a migration that rebuilds a rollup is never visible half done; the one-time upgrade to the rollup layout in #50 rebuilds both rollups in about 2 minutes on 7.9M calls, during which dashboard requests that read them wait, so run it in a quiet window), then runs `sql/02_load.sql` as `pipeline_role` in one transaction:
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
We are working with pseudo data: synthetic calls marked with `is_pseudo = true`, covering two years before the real data starts and every day of the real data, so recent ranges carry stress-test volume too.

Run `scripts/load.ps1 -Pseudo` (real plus pseudo) or `scripts/load.ps1 -PseudoOnly` (pseudo only). `scripts/gen_pseudo.py` writes the rows to the git-ignored `pseudo/`.

What the pseudo data contains:
- 730 days of history before the real data (2024-09-01 to 2026-08-31), then every real-data day through the last real call, alongside the real calls
- About 10,000 calls a day on average by default (about 7.3M rows), each day between 5% and 300% of that average. Pseudo data is realistic traffic for stress-testing the stack. It is marked `is_pseudo`, and every query that must exclude it filters on that column; the dashboard shows a banner while it is included
- Weekends much quieter; quarter-end weeks and seasonal peaks busier
- Real campaign and office ids, plus pseudo-only sources and offices that phase out before the real data
- Offices in proportion to the real data, so the busiest regions get the most calls
- Outcomes, answer and booking rates that vary by day and by source
- Phase-outs that shift the channel and office mix, not total volume
- Real-data errors at real rates: about 8% of calls with later versions, about 1% of answered calls with no outcome, about 3% with no campaign
- Pseudo rows enter `raw.calls` (flagged `is_pseudo`, kept out of the real-data audit and dedupe) and go through the same dedupe as real rows
- Dated anomalies: outage, paused ads, tracking misconfiguration, pricing change, promo and storm surges, staffing shortage, holidays
- Same output for the same seed; `-PseudoDailyCalls <n>` sets the daily average (default 10,000, CI uses 300)
- Pseudo volume is far above the real volume (about 83 calls a day), so from the "Real data starts" line on, real calls are about 1% of each day and pseudo calls carry the volume

Pseudo rows sit in the same tables as real rows, with `is_pseudo = true`. Endpoints leave them out unless `include_pseudo=true`; the dashboard sends that by default, because pseudo data is how the stack is stress-tested. When the switch is on, the dashboard shows a banner and a "Real data starts" line on the volume chart. A real reload truncates everything, pseudo rows included. Reloading pseudo data deletes and reinserts every pseudo row, so large sets leave dead rows for autovacuum to clear.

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

`calls_daily` holds one row per day, campaign, location, outcome, answered flag and pseudo flag, with call, revenue and call-second totals and the Insights bucket counts. `agents_daily` holds the same grain plus agent, for calls with an agent, and feeds the office agent counts and the Insights agent board. Day-level and whole-range queries (summary, sources, offices, daily series) read those rollup rows for full UTC days and the `calls` table only for the partial first and last day and for hourly views, so cost follows the number of days, not the number of calls.

Triggers on `calls` keep `calls_daily` and `agents_daily` in step from one pass over the changed rows. Every insert, delete, update or truncate of `calls`, by any role, applies the same change to both in the same transaction, so the two commit or roll back together. The trigger function runs as the schema owner (`SECURITY DEFINER` with a fixed `search_path`), because `pipeline_role` has no UPDATE right. If a change would drive a rollup count below zero, which only happens when `calls_daily` was edited by hand, the change to `calls` fails with an error naming `sql/02_rollup.sql`. Applying `sql/01_schema.sql` to a database whose `calls_daily` is empty builds it once, in the same transaction that creates the triggers and with writes to `calls` blocked, so no write can slip in between. Concurrent writers lock rollup rows in a fixed order, so they wait for each other instead of deadlocking. Only the triggers can write `calls_daily`. `pipeline_role` can read it but has no write rights on it, and a guard trigger on `calls_daily` rejects direct inserts, updates, deletes and truncates from every role, the admin included. Writes are allowed only from inside the `calls` triggers or when a transaction sets `invo.rollup_rebuild = on`, which only the schema backfill and `sql/02_rollup.sql` do. A superuser can still disable triggers, which Postgres cannot prevent; that is a deliberate step. To rebuild it by hand, run as the admin `psql -1 -v ON_ERROR_STOP=1 -v pseudo=false -f sql/02_rollup.sql` and the same with `pseudo=true`. The script locks `calls` against writes and must run as one transaction (`-1`).

The backend also reconciles the two tables in full: at startup and then every 30 minutes (`ROLLUP_RECONCILE_SECONDS`, with a 10-minute query time limit), one read-only query compares every day and pseudo flag of `calls_daily` with a fresh aggregate of `calls`: call count, revenue, call seconds, and checksums over the grouping columns (campaign, location, outcome, answered) weighted by calls, revenue, seconds and bucket counts, plus the same for `agents_daily` with the agent added, so calls, revenue or bucket counts moved between groups within a day are caught too. This takes about 15 to 17 s on 7.9M calls, up from about 6 s before the bucket checksums were added. Each backend process runs its own check, so running several workers multiplies that cost. This catches drift the triggers cannot, such as changes made with triggers disabled. Requests whose date range touches a mismatched day read `calls` directly, other ranges keep using the rollup, and if no full check has succeeded in the last three intervals (90 minutes by default) every request reads `calls`. The Diagnostics tab shows when the last full check ran, how many days it compared and which ones differ.

As a second line of defense, each rollup-backed request first checks on its own connection that `calls_daily` exists and ends on the same day as `calls` for real and pseudo rows. If not, that request reads `calls` directly, which is slower but correct, and the Diagnostics tab marks the API degraded.

`calls_meta` is a one-row table with the values the filters need: first and last call, first and last real call, counts of real, pseudo and unattributed calls (from which `has_pseudo` and the unattributed flags are generated), and a version number. Triggers on `calls` keep it current in the same transaction as every change, and the work is bounded by the rows the statement changed. Updates that leave start time, pseudo flag and campaign unchanged are skipped, without locking or a version bump. Otherwise counts are adjusted by the inserted and deleted rows, and the first and last call are widened from inserted rows. They are looked up again, as an index endpoint lookup on `started_at` (`sql/01_schema.sql` creates both indexes it needs), only when a deleted or updated row was the first or last one. When no pseudo (or no real) calls remain, the range comes from the other kind without a lookup, and truncate resets it. If a change would drive a stored count below zero, which only happens after writes with triggers disabled, the trigger logs a warning and recomputes the row from `calls` instead of failing the write. Changes to `campaigns` or `locations` bump the version. Every other writer to `calls`, `campaigns` or `locations` locks the row until commit, so concurrent loads queue behind each other instead of leaving it stale. Loads already run one at a time (they truncate or delete whole tables), so this costs nothing in practice. A hand-written transaction that edits `campaigns` and then `calls` while another does the reverse can deadlock on that row; Postgres detects this, rolls one of them back with an error, and nothing is left half-applied. It has the same guard, rights and rebuild path as `calls_daily` (`sql/02_rollup.sql` recomputes it with one full count). `scripts/load.ps1` applies `sql/01_schema.sql` before every load, so existing databases get the table on their next load. The full recompute runs only when the row is first created, and the two indexes are only built if missing (on a new database the table is still empty). Until then the backend reads the values from `calls` and the Diagnostics tab reports `calls_meta` as missing. `GET /api/filters` and the default end date of every request read this row instead of querying `calls`, and the backend keeps the full `/api/filters` response in memory until the version changes, that is, until the next load. The full check compares the row, counts included, with values derived from the same scan of `calls` it already makes for `calls_daily`, and the stored values are used only after a recent check matched. Otherwise, and before the first check finishes, they are read from `calls` directly. Most of those reads are index lookups, but the pseudo and unattributed checks can scan when such calls are rare. The Diagnostics tab reports a mismatch or a failed check, next to any `calls_daily` problem. If the `calls_meta` part of the check fails for any reason other than a timeout, `calls_daily` is still checked on its own. As with `calls_daily`, changes made with triggers disabled stay invisible until the next full check (at most 30 minutes by default); after that, filters read `calls` directly until the row is rebuilt.

Checks: `scripts/ci/check_rollup_triggers.sql` (run in CI) inserts, deletes, updates and truncates `calls` as the real roles, compares `calls_daily` and `agents_daily` (every bucket column included) with a fresh aggregate of `calls` and `calls_meta` with live values after each step, tries direct writes to both, then rolls back. `backend/tests/test_calls_meta.py` checks that filters built from `calls_meta` equal the live ones and that the cache only changes with the version. `backend/tests/test_rollup.py` compares the rollup and `calls` paths across ranges and filters, and requires every `calls` column to be listed as rolled up or not rolled up, so adding a column forces a decision about the rollup. `calls_daily` needs no grants of its own: the default privileges in `sql/01_schema.sql` give `dashboard_role` read-only access and `pipeline_role` the same rights as every other table, and `backend/tests/test_privileges.py` checks both.

Each real load (`sql/02_load.sql`) ends by running `sql/02_load_audit.sql` in its own transaction after the data commits, so an audit failure cannot roll back a load. It rewrites the `load_audit` table with what the load read, dropped and flagged. The Diagnostics tab shows it, so rows that were filtered out are evaluated at ingest rather than re-derived later. The Diagnostics tab also charts connection-pool usage per minute and lists which endpoints held connections.

## Insights tab

The Insights tab follows the same filters as the Overview. Hour and weekday use each office's local time; caller-based charts link calls by `caller_number_hash` across the whole history, while the filters choose which calls start each journey. Follow-up windows are 24 hours and 7 days, and only calls at least 7 days older than the latest call are counted, so every call has had its full window. A caller's journey starts from their first booking ever, and only counts if that booking matches the filters. The qualified-not-booked pool counts callers whose qualified call was not followed by a booking.

The caller-history parts of Insights (open leads, missed-call and voicemail follow-up, caller journeys, new vs returning) read a precomputed table, `call_journey`, instead of searching each caller's history per request:

- **What it holds:** one row per call and pseudo scope (real only, real plus pseudo) with that call's journey facts: returning caller, booked later, called back within 24 hours or 7 days, booked within 7 days, first booking, calls and days to book.
- **When it is built:** at the end of every load (`sql/02_call_journey.sql`, included by `02_load.sql` and `02_load_pseudo.sql`), in the same transaction, using one sorted pass over `calls` with window functions.
- **What else it copies:** the filter columns of each call (campaign, office, outcome, answered, revenue, pseudo flag, caller), so the caller-history sections read `call_journey` alone and never join back to `calls`.
- **Freshness:** `call_journey_state` holds one row while the table matches `calls`. A trigger on `calls` deletes that row on any insert, update, delete or truncate. Until the next load (or a manual rebuild) the caller-history cards show "updating" and the API returns those sections as `null` with `journey_status: "updating"`; the rest of Insights is unaffected. There is no live fallback, because it timed out on large ranges. Rebuild by hand as the admin with `psql -1 -v ON_ERROR_STOP=1 -f sql/02_call_journey.sql`.
- **Caveats:** the rebuild adds time to every load (2 to 5 minutes on 7.9M calls) and briefly blocks Insights while it swaps in the new rows, and the 7-day follow-up window is fixed into the table (changing `FOLLOW_UP_DAYS` makes it stale until rebuilt with a matching window).
- **Checks:** `backend/tests/test_journey.py` compares the table-backed sections with a live reference query kept in the test file, across ranges, filters and both pseudo scopes, and checks the "updating" response.

### Long ranges read the daily rollups

Ranges longer than 30 days read `calls_daily` and `agents_daily` for whole UTC days and `calls` only for the partial first and last day, the same way the Overview does. Ranges of 30 days or less, any range the rollup health checks don't trust, and any range in which an office's time zone is off the whole hour on any day (India, Newfoundland, Lord Howe and similar, because the rollups count calls per UTC hour) read `calls` call by call. The response says which path ran in `estimated`.

- **Exact on both paths:** source quality, answer rate by local hour and weekday, call length bands, booking value chart, average call length and booking value, agent calls, bookings, revenue and expected bookings, and every caller-history section.
- **Estimated on the rollup path:** call length percentiles (p10 to p90) per outcome, median booking value, and each agent's median call length. They are interpolated inside count buckets, so each is within one bucket of the exact value: 5 s up to a minute, 15 s up to 5 minutes, 30 s up to 15 minutes, $25 for booking value. Calls of 15 minutes or more, and bookings of $1,000 or more, fall in one open bucket and are reported at its lower edge. The cards that show estimates carry an "≈ estimated" tag.
- **Buckets:** `calls_daily` has a count column per UTC hour (`h00` to `h23`), per call-length bucket (`d00` to `d48`) and per $25 booking-value bucket (`v00` to `v40`, booked calls with revenue only), plus total call seconds. `agents_daily` has the call-length buckets. `backend/app/buckets.py` defines the edges, the band edges and `$100` value bins line up with them, and a test checks the database columns and bucket formulas against it.
- **Checks:** `backend/tests/test_insights_rollup.py` forces the rollup path on short and long ranges and requires every exact section to equal the per-call path and every estimate to land within its bucket width.
