\set ON_ERROR_STOP on
BEGIN;

CREATE TEMP VIEW rollup_drift AS
WITH expected AS (
    SELECT (started_at AT TIME ZONE 'UTC')::date AS day, campaign_id, location_id, outcome, answered, agent_id,
           is_pseudo, count(*)::integer AS calls, COALESCE(sum(revenue_usd), 0) AS revenue
    FROM calls GROUP BY 1, 2, 3, 4, 5, 6, 7
),
actual AS (
    SELECT day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo, calls, revenue FROM calls_daily
)
(SELECT * FROM expected EXCEPT ALL SELECT * FROM actual)
UNION ALL
(SELECT * FROM actual EXCEPT ALL SELECT * FROM expected);

CREATE TEMP TABLE rollup_steps (step text, drift bigint, rolled bigint);
CREATE FUNCTION pg_temp.record_step(label text) RETURNS void LANGUAGE sql AS $$
    INSERT INTO rollup_steps SELECT label, (SELECT count(*) FROM rollup_drift), (SELECT count(*) FROM calls_daily)
$$;
GRANT SELECT ON rollup_drift TO pipeline_role;
GRANT INSERT, SELECT ON rollup_steps TO pipeline_role;

SELECT pg_temp.record_step('loaded');

SET LOCAL ROLE pipeline_role;

INSERT INTO calls (call_id, started_at, ended_at, duration_seconds, caller_number_hash, tracking_number, campaign_id,
                   marketing_channel, location_id, answered, outcome, revenue_usd, agent_id, updated_at, dq_flag,
                   is_pseudo)
SELECT 'rollup_check_' || call_id, started_at + interval '1 day', ended_at + interval '1 day', duration_seconds,
       caller_number_hash, tracking_number, campaign_id, marketing_channel, location_id, answered, outcome,
       revenue_usd, agent_id, updated_at, dq_flag, is_pseudo
FROM calls ORDER BY call_id LIMIT 500;
SELECT pg_temp.record_step('pipeline insert');

DELETE FROM calls WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id DESC LIMIT 300);
SELECT pg_temp.record_step('pipeline delete');

DELETE FROM calls WHERE call_id IN (SELECT call_id FROM calls WHERE NOT is_pseudo ORDER BY call_id LIMIT 50);
SELECT pg_temp.record_step('pipeline delete real');

RESET ROLE;

UPDATE calls
SET started_at = started_at + interval '3 days', outcome = 'booked', revenue_usd = COALESCE(revenue_usd, 0) + 10,
    campaign_id = NULL
WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id LIMIT 200);
SELECT pg_temp.record_step('admin update');

UPDATE calls SET agent_id = agent_id WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id LIMIT 100);
SELECT pg_temp.record_step('no-op update');

SET LOCAL ROLE pipeline_role;
TRUNCATE calls;
SELECT pg_temp.record_step('pipeline truncate');
RESET ROLE;

CREATE TEMP TABLE rollup_guard (attempt text, blocked boolean);
DO $$
DECLARE
    attempt text;
BEGIN
    FOREACH attempt IN ARRAY ARRAY[
        'DELETE FROM calls_daily WHERE false',
        'UPDATE calls_daily SET calls = calls WHERE false',
        'INSERT INTO calls_daily SELECT * FROM calls_daily WHERE false',
        'TRUNCATE calls_daily'
    ] LOOP
        BEGIN
            EXECUTE attempt;
            INSERT INTO rollup_guard VALUES (attempt, false);
        EXCEPTION WHEN raise_exception THEN
            INSERT INTO rollup_guard VALUES (attempt, true);
        END;
    END LOOP;
END
$$;

SELECT step, drift, rolled FROM rollup_steps;
SELECT attempt, blocked FROM rollup_guard;

DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(step || ' (' || drift || ' rows differ)', ', ') INTO bad FROM rollup_steps WHERE drift > 0;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'calls_daily drifted from calls after: %', bad;
    END IF;
    IF (SELECT rolled FROM rollup_steps WHERE step = 'loaded') = 0 THEN
        RAISE EXCEPTION 'calls_daily was empty before the check started';
    END IF;
    SELECT string_agg(attempt, ', ') INTO bad FROM rollup_guard WHERE NOT blocked;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'admin wrote calls_daily directly: %', bad;
    END IF;
    IF (SELECT rolled FROM rollup_steps WHERE step = 'pipeline truncate') <> 0 THEN
        RAISE EXCEPTION 'truncating calls left rows in calls_daily';
    END IF;
END
$$;

ROLLBACK;
