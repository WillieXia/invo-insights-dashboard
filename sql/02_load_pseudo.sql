BEGIN;

DELETE FROM calls WHERE is_pseudo;
DELETE FROM campaigns WHERE is_pseudo;
DELETE FROM locations WHERE is_pseudo;

\copy locations (location_id, name, timezone, is_pseudo) FROM 'pseudo/locations.csv' WITH (FORMAT csv, HEADER true)
\copy campaigns (campaign_id, name, channel, daily_budget_usd, is_pseudo) FROM 'pseudo/campaigns.csv' WITH (FORMAT csv, HEADER true)
\copy calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, dq_flag, is_pseudo) FROM 'pseudo/calls.csv' WITH (FORMAT csv, HEADER true)

COMMIT;
