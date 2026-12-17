\getenv batch_file BATCH_FILE

BEGIN;
LOCK TABLE calls IN SHARE ROW EXCLUSIVE MODE;

SELECT EXISTS (SELECT 1 FROM raw.load_batches WHERE source_file = :'batch_file') AS already_loaded,
       EXISTS (SELECT 1 FROM call_journey_state WHERE follow_up_days = 7) AS journey_fresh \gset

\if :already_loaded
\echo Skipping :batch_file, already loaded
ROLLBACK;
\else

CREATE TEMP TABLE batch (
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
    updated_at text
) ON COMMIT DROP;

\copy batch FROM 'data/.batch/current.csv' WITH (FORMAT csv, HEADER match)

INSERT INTO raw.load_batches (source_file, rows) SELECT :'batch_file', count(*) FROM batch;

INSERT INTO raw.calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, source_file)
SELECT call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, :'batch_file'
FROM batch;

CREATE TEMP TABLE changed ON COMMIT DROP AS SELECT DISTINCT call_id FROM batch;

CREATE TEMP TABLE replaced ON COMMIT DROP AS
SELECT c.call_id, c.started_at, c.caller_number_hash FROM calls c JOIN changed USING (call_id);

DELETE FROM calls c USING changed WHERE c.call_id = changed.call_id;

INSERT INTO calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, dq_flag)
SELECT DISTINCT ON (r.call_id)
    r.call_id,
    r.started_at::timestamptz,
    r.ended_at::timestamptz,
    r.duration_seconds::integer,
    r.caller_number_hash,
    r.tracking_number,
    r.campaign_id,
    r.marketing_channel,
    r.location_id,
    r.answered::boolean,
    r.outcome,
    r.revenue_usd::numeric,
    r.agent_id,
    r.updated_at::timestamptz,
    CASE
        WHEN r.campaign_id IS NULL THEN 'missing_campaign'
        WHEN r.answered::boolean AND r.outcome IS NULL THEN 'answered_no_outcome'
    END
FROM raw.calls r
JOIN changed USING (call_id)
WHERE NOT r.is_pseudo
ORDER BY r.call_id, r.updated_at::timestamptz DESC, r.row_id DESC;

\if :journey_fresh
\ir 02_call_journey_callers.sql
\else
\ir 02_call_journey.sql
\endif

COMMIT;

\set ON_ERROR_STOP off
BEGIN;
\ir 02_load_audit.sql
COMMIT;
\set ON_ERROR_STOP on
\endif
