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

CREATE UNIQUE INDEX IF NOT EXISTS calls_daily_grain_idx ON calls_daily
    (day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo) NULLS NOT DISTINCT;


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

CREATE OR REPLACE FUNCTION calls_daily_apply() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
DECLARE
    cols constant text := 'started_at, campaign_id, location_id, outcome, answered, agent_id, is_pseudo, revenue_usd';
    changed text;
    negative bigint;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        TRUNCATE calls_daily;
        RETURN NULL;
    ELSIF TG_OP = 'INSERT' THEN
        changed := format('SELECT %s, 1 AS sign FROM new_rows', cols);
    ELSIF TG_OP = 'DELETE' THEN
        changed := format('SELECT %s, -1 AS sign FROM old_rows', cols);
    ELSE
        changed := format('SELECT %1$s, 1 AS sign FROM new_rows UNION ALL SELECT %1$s, -1 FROM old_rows', cols);
    END IF;
    EXECUTE format($q$
        INSERT INTO calls_daily AS d (day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo,
                                      calls, revenue)
        SELECT (started_at AT TIME ZONE 'UTC')::date, campaign_id, location_id, outcome, answered, agent_id,
               is_pseudo, sum(sign), COALESCE(sum(sign * revenue_usd), 0)
        FROM (%s) s
        GROUP BY 1, 2, 3, 4, 5, 6, 7
        HAVING sum(sign) <> 0 OR COALESCE(sum(sign * revenue_usd), 0) <> 0
        ORDER BY 1, 2, 3, 4, 5, 6, 7
        ON CONFLICT (day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo)
        DO UPDATE SET calls = d.calls + EXCLUDED.calls, revenue = d.revenue + EXCLUDED.revenue
    $q$, changed);
    IF TG_OP <> 'INSERT' THEN
        EXECUTE format($q$
            WITH days AS (SELECT DISTINCT (started_at AT TIME ZONE 'UTC')::date AS day FROM (%s) s)
            SELECT count(*) FILTER (WHERE d.calls < 0 OR (d.calls = 0 AND d.revenue <> 0))
            FROM calls_daily d JOIN days USING (day)
        $q$, changed) INTO negative;
        IF negative > 0 THEN
            RAISE EXCEPTION 'calls_daily no longer matches calls for % groups; rebuild it with sql/02_rollup.sql',
                negative;
        END IF;
        EXECUTE format($q$
            DELETE FROM calls_daily d
            WHERE d.calls = 0
              AND d.day IN (SELECT DISTINCT (started_at AT TIME ZONE 'UTC')::date FROM (%s) s)
        $q$, changed);
    END IF;
    RETURN NULL;
END
$fn$;

REVOKE ALL ON FUNCTION calls_daily_apply() FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_daily_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
BEGIN
    IF pg_trigger_depth() > 1 OR current_setting('invo.rollup_rebuild', true) = 'on' THEN
        RETURN NULL;
    END IF;
    RAISE EXCEPTION 'calls_daily is maintained by triggers on calls and cannot be written directly'
        USING HINT = 'Change calls instead, or rebuild calls_daily with sql/02_rollup.sql.';
END
$fn$;

REVOKE ALL ON FUNCTION calls_daily_guard() FROM PUBLIC;

DO $$
BEGIN
    LOCK TABLE calls IN SHARE ROW EXCLUSIVE MODE;
    PERFORM set_config('invo.rollup_rebuild', 'on', true);

    CREATE OR REPLACE TRIGGER calls_daily_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON calls_daily
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_guard();

    CREATE OR REPLACE TRIGGER calls_daily_on_insert AFTER INSERT ON calls
        REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_apply();
    CREATE OR REPLACE TRIGGER calls_daily_on_delete AFTER DELETE ON calls
        REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_apply();
    CREATE OR REPLACE TRIGGER calls_daily_on_update AFTER UPDATE ON calls
        REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_apply();
    CREATE OR REPLACE TRIGGER calls_daily_on_truncate AFTER TRUNCATE ON calls
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_apply();

    INSERT INTO calls_daily (day, campaign_id, location_id, outcome, answered, agent_id, is_pseudo, calls, revenue)
    SELECT (started_at AT TIME ZONE 'UTC')::date, campaign_id, location_id, outcome, answered, agent_id, is_pseudo,
           count(*), COALESCE(sum(revenue_usd), 0)
    FROM calls
    WHERE NOT EXISTS (SELECT 1 FROM calls_daily)
    GROUP BY 1, 2, 3, 4, 5, 6, 7;

    PERFORM set_config('invo.rollup_rebuild', 'off', true);
END
$$;

CREATE TABLE IF NOT EXISTS call_journey (
    include_pseudo boolean NOT NULL,
    started_at timestamptz NOT NULL,
    call_id text NOT NULL,
    is_returning boolean NOT NULL,
    booked_later boolean NOT NULL,
    callback_24h boolean NOT NULL,
    callback_7d boolean NOT NULL,
    booked_7d boolean NOT NULL,
    first_booking boolean NOT NULL,
    calls_to_book integer,
    days_to_book integer,
    PRIMARY KEY (include_pseudo, started_at, call_id)
);

CREATE TABLE IF NOT EXISTS call_journey_state (
    built_at timestamptz NOT NULL,
    follow_up_days integer NOT NULL
);

CREATE OR REPLACE VIEW call_journey_source AS
WITH scoped AS (
    SELECT s.include_pseudo, c.call_id, c.caller_number_hash AS h, c.started_at AS t,
           COALESCE(c.outcome = 'booked', false) AS booked
    FROM (VALUES (false), (true)) s(include_pseudo)
    JOIN calls c ON s.include_pseudo OR NOT c.is_pseudo
), w AS (
    SELECT include_pseudo, call_id, h, t, booked,
           min(t) OVER caller AS first_at,
           max(t) FILTER (WHERE booked) OVER caller AS last_booked,
           count(*) OVER (caller_time RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS calls_upto,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND CURRENT ROW) AS peers,
           count(*) FILTER (WHERE booked) OVER (caller_time RANGE BETWEEN CURRENT ROW AND CURRENT ROW) AS booked_peers,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '24 hours' FOLLOWING) AS within_24h,
           count(*) OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '7 days' FOLLOWING) AS within_7d,
           count(*) FILTER (WHERE booked)
               OVER (caller_time RANGE BETWEEN CURRENT ROW AND INTERVAL '7 days' FOLLOWING) AS booked_within_7d,
           row_number() OVER (PARTITION BY include_pseudo, h, booked ORDER BY t, call_id) AS booking_rank
    FROM scoped
    WINDOW caller AS (PARTITION BY include_pseudo, h), caller_time AS (PARTITION BY include_pseudo, h ORDER BY t)
)
SELECT include_pseudo,
       t AS started_at,
       call_id,
       h AS caller_number_hash,
       h IS NOT NULL AND first_at < t AS is_returning,
       h IS NOT NULL AND COALESCE(last_booked >= t, false) AS booked_later,
       h IS NOT NULL AND within_24h > peers AS callback_24h,
       h IS NOT NULL AND within_7d > peers AS callback_7d,
       h IS NOT NULL AND booked_within_7d > booked_peers AS booked_7d,
       h IS NOT NULL AND booked AND booking_rank = 1 AS first_booking,
       CASE WHEN h IS NOT NULL AND booked AND booking_rank = 1 THEN calls_upto END AS calls_to_book,
       CASE WHEN h IS NOT NULL AND booked AND booking_rank = 1
            THEN floor(extract(epoch FROM t - first_at) / 86400)::int END AS days_to_book
FROM w;

CREATE TABLE IF NOT EXISTS raw.load_batches (
    source_file text PRIMARY KEY,
    rows integer NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raw_calls_real_call_id_idx ON raw.calls (call_id) WHERE NOT is_pseudo;

CREATE OR REPLACE FUNCTION call_journey_stale() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
BEGIN
    DELETE FROM call_journey_state;
    RETURN NULL;
END
$fn$;

REVOKE ALL ON FUNCTION call_journey_stale() FROM PUBLIC;

CREATE OR REPLACE TRIGGER call_journey_stale AFTER INSERT OR UPDATE OR DELETE ON calls
    FOR EACH STATEMENT EXECUTE FUNCTION call_journey_stale();
CREATE OR REPLACE TRIGGER call_journey_stale_on_truncate AFTER TRUNCATE ON calls
    FOR EACH STATEMENT EXECUTE FUNCTION call_journey_stale();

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

REVOKE INSERT, DELETE, TRUNCATE ON calls_daily FROM pipeline_role;
