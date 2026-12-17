CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.calls (
    row_id bigint GENERATED ALWAYS AS IDENTITY,
    call_id text,
    started_at text,
    ended_at text,
    duration_seconds text,
    caller_number_hash text,
    tracking_number text,
    campaign_id text,
    marketing_channel text,
    location_id text,
    answered text,
    outcome text,
    revenue_usd text,
    agent_id text,
    updated_at text,
    source_file text NOT NULL DEFAULT 'calls.csv',
    loaded_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE raw.calls ADD COLUMN IF NOT EXISTS is_pseudo boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS raw.campaigns (
    row_id bigint GENERATED ALWAYS AS IDENTITY,
    campaign_id text,
    name text,
    channel text,
    daily_budget_usd text,
    source_file text NOT NULL DEFAULT 'campaigns.csv',
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS raw.locations (
    row_id bigint GENERATED ALWAYS AS IDENTITY,
    location_id text,
    name text,
    timezone text,
    source_file text NOT NULL DEFAULT 'locations.csv',
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS locations (
    location_id text PRIMARY KEY,
    name text NOT NULL,
    timezone text NOT NULL,
    is_pseudo boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id text PRIMARY KEY,
    name text NOT NULL,
    channel text NOT NULL,
    daily_budget_usd numeric(10, 2) NOT NULL CHECK (daily_budget_usd >= 0),
    is_pseudo boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS calls (
    call_id text PRIMARY KEY,
    started_at timestamptz NOT NULL,
    ended_at timestamptz NOT NULL,
    duration_seconds integer NOT NULL CHECK (duration_seconds > 0),
    caller_number_hash text NOT NULL,
    tracking_number text NOT NULL,
    campaign_id text REFERENCES campaigns (campaign_id),
    marketing_channel text NOT NULL,
    location_id text NOT NULL REFERENCES locations (location_id),
    answered boolean NOT NULL,
    outcome text CHECK (outcome IN ('booked', 'qualified_lead', 'not_qualified', 'missed', 'voicemail')),
    revenue_usd numeric(10, 2) CHECK (revenue_usd >= 0),
    agent_id text,
    updated_at timestamptz NOT NULL,
    dq_flag text,
    is_pseudo boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS calls_daily (
    day date NOT NULL,
    campaign_id text,
    location_id text NOT NULL,
    outcome text,
    answered boolean NOT NULL,
    agent_id text,
    is_pseudo boolean NOT NULL,
    calls integer NOT NULL,
    revenue numeric NOT NULL
);

CREATE INDEX IF NOT EXISTS calls_daily_day_idx ON calls_daily (day);

CREATE TABLE IF NOT EXISTS load_audit (
    check_name text PRIMARY KEY,
    position integer NOT NULL,
    label text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
    rows integer NOT NULL,
    total integer NOT NULL,
    detail text NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE locations ADD COLUMN IF NOT EXISTS is_pseudo boolean NOT NULL DEFAULT false;
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS is_pseudo boolean NOT NULL DEFAULT false;
ALTER TABLE calls ADD COLUMN IF NOT EXISTS is_pseudo boolean NOT NULL DEFAULT false;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pipeline_role') THEN
        CREATE ROLE pipeline_role NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dashboard_role') THEN
        CREATE ROLE dashboard_role NOLOGIN;
    END IF;
END
$$;

REVOKE CREATE ON SCHEMA raw, public FROM pipeline_role;
REVOKE UPDATE ON ALL TABLES IN SCHEMA raw, public FROM pipeline_role;
GRANT USAGE ON SCHEMA raw, public TO pipeline_role;
GRANT SELECT, INSERT, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA raw, public TO pipeline_role;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA raw TO pipeline_role;
GRANT USAGE ON SCHEMA public TO dashboard_role;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO dashboard_role;
REVOKE ALL ON SCHEMA raw FROM dashboard_role;

ALTER DEFAULT PRIVILEGES IN SCHEMA raw, public GRANT SELECT, INSERT, DELETE, TRUNCATE ON TABLES TO pipeline_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA raw GRANT USAGE ON SEQUENCES TO pipeline_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO dashboard_role;
