BEGIN;

DELETE FROM calls WHERE is_pseudo;
DELETE FROM campaigns WHERE is_pseudo;
DELETE FROM locations WHERE is_pseudo;
DELETE FROM raw.calls WHERE is_pseudo;

\copy locations (location_id, name, timezone, is_pseudo) FROM 'pseudo/locations.csv' WITH (FORMAT csv, HEADER true)
\copy campaigns (campaign_id, name, channel, daily_budget_usd, is_pseudo) FROM 'pseudo/campaigns.csv' WITH (FORMAT csv, HEADER true)
\copy raw.calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, is_pseudo, source_file) FROM 'pseudo/calls.csv' WITH (FORMAT csv, HEADER true)

INSERT INTO calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, dq_flag, is_pseudo)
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
    END,
    true
FROM raw.calls
WHERE is_pseudo
ORDER BY call_id, updated_at::timestamptz DESC, row_id DESC;

\set pseudo true
\ir 02_rollup.sql

COMMIT;
