BEGIN;

TRUNCATE raw.calls, raw.campaigns, raw.locations;
TRUNCATE calls, campaigns, locations, calls_daily;

\copy raw.locations (location_id, name, timezone) FROM 'data/locations.csv' WITH (FORMAT csv, HEADER true)
\copy raw.campaigns (campaign_id, name, channel, daily_budget_usd) FROM 'data/campaigns.csv' WITH (FORMAT csv, HEADER true)
\copy raw.calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at) FROM 'data/calls.csv' WITH (FORMAT csv, HEADER true)

INSERT INTO locations (location_id, name, timezone)
SELECT location_id, name, timezone FROM raw.locations;

INSERT INTO campaigns (campaign_id, name, channel, daily_budget_usd)
SELECT campaign_id, name, channel, daily_budget_usd::numeric FROM raw.campaigns;

INSERT INTO calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, dq_flag)
SELECT DISTINCT ON (call_id)
    call_id,
    started_at::timestamptz,
    ended_at::timestamptz,
    duration_seconds::integer,
    caller_number_hash,
    tracking_number,
    campaign_id,
    marketing_channel,
    location_id,
    answered::boolean,
    outcome,
    revenue_usd::numeric,
    agent_id,
    updated_at::timestamptz,
    CASE
        WHEN campaign_id IS NULL THEN 'missing_campaign'
        WHEN answered::boolean AND outcome IS NULL THEN 'answered_no_outcome'
    END
FROM raw.calls
WHERE NOT is_pseudo
ORDER BY call_id, updated_at::timestamptz DESC, row_id DESC;

\set pseudo false
\ir 02_rollup.sql

COMMIT;

\set ON_ERROR_STOP off
BEGIN;
\ir 02_load_audit.sql
COMMIT;
\set ON_ERROR_STOP on
