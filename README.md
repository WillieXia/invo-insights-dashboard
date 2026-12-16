# invo-insights-dashboard

Inbound call insights dashboard: call outcomes by marketing source, volume over time, a recent-calls feed, and filters. FastAPI + React on local Postgres.

## Layout
- `sql/` schema (raw and clean tables), load, indexes, dashboard and pipeline logins
- `scripts/load.ps1` loads `data/*.csv` into Postgres in one transaction
- `backend/` FastAPI API (`/api/filters`, `/summary`, `/outcomes-by-source`, `/volume`, `/calls`) and pytest suite
- `frontend/` Vite + React + TypeScript + Recharts dashboard
- `docs/dashboard-wireframes.svg` low-fidelity wireframes

## Setup
1. Copy `.env.example` to `.env` and set `PGPASSWORD` (admin, used only for schema setup). Set a password for `pipeline_role` with `ALTER ROLE pipeline_role PASSWORD '...'`, put it in `PIPELINE_PASSWORD`, then run `scripts/load.ps1`. The script applies the schema as the admin and loads the CSVs as `pipeline_role`, which can read and replace rows but cannot update rows, create or drop tables, or write server files.
2. Run `sql/03_indexes.sql`, `sql/04_dashboard_login.sql`, and `sql/05_filter_indexes.sql`, set a password for `dashboard_role`, and put `DATABASE_URL=postgresql://dashboard_role:<password>@localhost:5432/invo_insights` in `backend/.env`.
3. Backend: `python -m venv backend/.venv`, install `backend/requirements.txt`, then `uvicorn app.main:app --port 8000` from `backend/`.
4. Frontend: `npm install` then `npm run dev` from `frontend/`, and open http://localhost:5173.

## Tests
`python -m pytest` from `backend/` (needs the database loaded).
