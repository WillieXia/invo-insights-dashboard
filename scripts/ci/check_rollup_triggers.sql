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

CREATE TEMP VIEW meta_drift AS
SELECT m.version,
       (m.first_call, m.last_call, m.first_real, m.last_real, m.real_calls, m.pseudo_calls,
        m.unattributed_real_calls, m.unattributed_pseudo_calls)
           IS DISTINCT FROM (c.first_call, c.last_call, c.first_real, c.last_real, c.real_calls, c.pseudo_calls,
                             c.unattributed_real_calls, c.unattributed_pseudo_calls) AS drifted
FROM calls_meta m,
     (SELECT min(started_at) AS first_call, max(started_at) AS last_call,
             min(started_at) FILTER (WHERE NOT is_pseudo) AS first_real,
             max(started_at) FILTER (WHERE NOT is_pseudo) AS last_real,
             count(*) FILTER (WHERE NOT is_pseudo) AS real_calls,
             count(*) FILTER (WHERE is_pseudo) AS pseudo_calls,
             count(*) FILTER (WHERE campaign_id IS NULL AND NOT is_pseudo) AS unattributed_real_calls,
             count(*) FILTER (WHERE campaign_id IS NULL AND is_pseudo) AS unattributed_pseudo_calls
      FROM calls) c;

CREATE TEMP TABLE rollup_steps (ord integer GENERATED ALWAYS AS IDENTITY, step text, drift bigint, rolled bigint, meta_drifted boolean, meta_version bigint);
CREATE FUNCTION pg_temp.record_step(label text) RETURNS void LANGUAGE sql AS $$
    INSERT INTO rollup_steps (step, drift, rolled, meta_drifted, meta_version)
    SELECT label, (SELECT count(*) FROM rollup_drift), (SELECT count(*) FROM calls_daily),
           COALESCE((SELECT drifted FROM meta_drift), true), (SELECT version FROM meta_drift)
$$;
GRANT SELECT ON rollup_drift, meta_drift TO pipeline_role;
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

DELETE FROM calls WHERE NOT is_pseudo;
SELECT pg_temp.record_step('pipeline delete all real');

RESET ROLE;

UPDATE calls
SET started_at = started_at + interval '3 days', outcome = 'booked', revenue_usd = COALESCE(revenue_usd, 0) + 10,
    campaign_id = NULL
WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id LIMIT 200);
SELECT pg_temp.record_step('admin update');

UPDATE calls SET agent_id = agent_id WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id LIMIT 100);
SELECT pg_temp.record_step('no-op update');

SET LOCAL invo.rollup_rebuild = on;
UPDATE calls_meta SET real_calls = 0, pseudo_calls = 0;
SET LOCAL invo.rollup_rebuild = off;
DELETE FROM calls WHERE call_id = (SELECT call_id FROM calls ORDER BY call_id LIMIT 1);
SELECT pg_temp.record_step('delete after calls_meta drift');

UPDATE calls SET is_pseudo = NOT is_pseudo WHERE call_id IN (SELECT call_id FROM calls ORDER BY call_id DESC LIMIT 40);
SELECT pg_temp.record_step('pseudo flag flip');

DELETE FROM calls WHERE started_at = (SELECT max(started_at) FROM calls);
SELECT pg_temp.record_step('delete latest call');

DELETE FROM calls WHERE is_pseudo;
SELECT pg_temp.record_step('delete all pseudo');

UPDATE campaigns SET name = name WHERE false;
SELECT pg_temp.record_step('campaigns change');
UPDATE locations SET name = name WHERE false;
SELECT pg_temp.record_step('locations change');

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
        'TRUNCATE calls_daily',
        'DELETE FROM calls_meta WHERE false',
        'UPDATE calls_meta SET version = version WHERE false',
        'INSERT INTO calls_meta (id) SELECT id FROM calls_meta WHERE false',
        'TRUNCATE calls_meta'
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

SELECT step, drift, rolled, meta_drifted, meta_version FROM rollup_steps ORDER BY ord;
SELECT attempt, blocked FROM rollup_guard;

DO $$
DECLARE
    bad text;
BEGIN
    SELECT string_agg(step || ' (' || drift || ' rows differ)', ', ') INTO bad FROM rollup_steps WHERE drift > 0;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'calls_daily drifted from calls after: %', bad;
    END IF;
    SELECT string_agg(step, ', ') INTO bad FROM rollup_steps WHERE meta_drifted;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'calls_meta drifted from calls after: %', bad;
    END IF;
    SELECT string_agg(s.step, ', ') INTO bad
    FROM (SELECT step, meta_version, lag(meta_version) OVER (ORDER BY ord) AS previous FROM rollup_steps) s
    WHERE s.previous IS NOT NULL AND s.step <> 'no-op update' AND s.meta_version <= s.previous;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'calls_meta version did not advance after: %', bad;
    END IF;
    IF (SELECT meta_version <> lag FROM (SELECT step, meta_version, lag(meta_version) OVER (ORDER BY ord)
                                         FROM rollup_steps) s WHERE step = 'no-op update') THEN
        RAISE EXCEPTION 'an update that changed no filter values still bumped the calls_meta version';
    END IF;
    IF (SELECT rolled FROM rollup_steps WHERE step = 'loaded') = 0 THEN
        RAISE EXCEPTION 'calls_daily was empty before the check started';
    END IF;
    SELECT string_agg(attempt, ', ') INTO bad FROM rollup_guard WHERE NOT blocked;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'admin wrote calls_daily or calls_meta directly: %', bad;
    END IF;
    IF (SELECT rolled FROM rollup_steps WHERE step = 'pipeline truncate') <> 0 THEN
        RAISE EXCEPTION 'truncating calls left rows in calls_daily';
    END IF;
END
$$;

ROLLBACK;
