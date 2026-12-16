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

GRANT USAGE, CREATE ON SCHEMA raw TO pipeline_role;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA raw TO pipeline_role;
GRANT USAGE ON SCHEMA raw TO dashboard_role;
GRANT SELECT ON ALL TABLES IN SCHEMA raw TO dashboard_role;
