# invo-insights-dashboard

Inbound call insights dashboard: call outcomes by marketing source, volume over time, a recent-calls feed, and filters. FastAPI + React on local Postgres.

## Layout
- `sql/` schema (raw and clean tables), load, indexes, dashboard and pipeline logins
- `scripts/load.ps1` loads `data/*.csv` into Postgres in one transaction
- `backend/` FastAPI API (`/api/filters`, `/summary`, `/outcomes-by-source`, `/volume`, `/calls`) and pytest suite
- `frontend/` Vite + React + TypeScript + Recharts dashboard. Each KPI shows its change against the same number of days immediately before the range (labelled, for example, "vs prior 7 days"). When the range ends on the latest, partial day, both the current KPIs and the prior window stop at the latest call's time of day, so the partial day is compared with the same hours of the matching prior day. When the prior window starts before the loaded data, the card shows "No prior data".
- `docs/design-concepts/` five SVG design concepts. The dashboard implements `2-clinic-teal.svg`
- `scripts/gen_pseudo.py` generates two years of clearly flagged pseudo calls before the real data (see Pseudo data)
- `scripts/gen_fixture.py` generates small synthetic CSVs (no real data) into the git-ignored `fixtures/` for CI
- `docs/dashboard-wireframes.svg` low-fidelity wireframes

## Setup
1. Copy `.env.example` to `.env` and set `PGPASSWORD` (admin, used only for schema setup). Set a password for `pipeline_role` with `ALTER ROLE pipeline_role PASSWORD '...'`, put it in `PIPELINE_PASSWORD`, then run `scripts/load.ps1`. The script applies the schema as the admin and loads the CSVs as `pipeline_role`, which can read and replace rows but cannot update rows, create or drop tables, or write server files.
2. Run `sql/03_indexes.sql`, `sql/04_dashboard_login.sql`, and `sql/05_filter_indexes.sql`, set a password for `dashboard_role`, and put `DATABASE_URL=postgresql://dashboard_role:<password>@localhost:5432/invo_insights` in `backend/.env`.
3. Backend: `python -m venv backend/.venv`, install `backend/requirements.txt`, then `uvicorn app.main:app --port 8000` from `backend/`.
4. Frontend: `npm install` then `npm run dev` from `frontend/`, and open http://localhost:5173.

## Pseudo data
To test with two years of history, run `scripts/load.ps1 -Pseudo` (real load plus pseudo) or `scripts/load.ps1 -PseudoOnly` (only regenerate and reload the pseudo rows). `scripts/gen_pseudo.py` reads `data/*.csv`, learns the real mix of sources, offices, outcomes, hours, durations and revenue, and writes 730 days of calls before the first real call into the git-ignored `pseudo/`. It reuses the real campaign and office ids, adds pseudo-only sources and offices that phase out before the real data starts, ramps volume up toward the real level, and injects dated anomalies (outage, paused ads, tracking misconfiguration, pricing change, promo and storm surges, staffing shortage, holidays). Output is deterministic for a given seed.

Pseudo rows live in the same tables with `is_pseudo = true` on `calls`, `campaigns` and `locations`. Every endpoint excludes them unless `include_pseudo=true`, and the dashboard shows an "Include pseudo data" switch (off by default, kept in the URL as `pseudo=1`), a banner, a "Real data starts" marker on the volume chart, and a Pseudo tag in the call feed. A real reload (`scripts/load.ps1` without a pseudo flag) truncates everything, pseudo included.

## Tests
`python -m pytest` from `backend/` (needs the database loaded). Tests compute their expected values from the database, so they pass on the real data or the fixture. Frontend: `npm run build` and `npm test` from `frontend/`.

## CI
Every pull request runs `.github/workflows/ci.yml`: repo hygiene (no data, secrets, or code comments; gitleaks), database and API tests on Postgres 18 with the generated fixture, backend lint, format, types and audit (ruff, pyright, pip-audit), and frontend lint, build, tests and audit (biome, tsc, vite, npm audit). `All checks passed` is the single required status. CodeQL and Dependabot run alongside, and `.github/workflows/pr-risk.yml` adds a Claude risk rating (Low, Medium, High) to each PR description, blocking High until a human adds `risk-accepted`.
