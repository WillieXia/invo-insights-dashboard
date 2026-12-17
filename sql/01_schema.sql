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

CREATE TABLE IF NOT EXISTS calls_meta (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    version bigint NOT NULL DEFAULT 0,
    first_call timestamptz,
    last_call timestamptz,
    first_real timestamptz,
    last_real timestamptz,
    has_pseudo boolean NOT NULL DEFAULT false,
    unattributed_any boolean NOT NULL DEFAULT false,
    unattributed_real boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);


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
    RAISE EXCEPTION '% is maintained by triggers on calls and cannot be written directly', TG_TABLE_NAME
        USING HINT = format('Change calls instead, or rebuild %s with sql/02_rollup.sql.', TG_TABLE_NAME);
END
$fn$;

REVOKE ALL ON FUNCTION calls_daily_guard() FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_meta_recompute() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
BEGIN
    PERFORM 1 FROM calls_meta WHERE id FOR UPDATE;
    UPDATE calls_meta SET
        version = version + 1,
        first_call = (SELECT min(started_at) FROM calls),
        last_call = (SELECT max(started_at) FROM calls),
        first_real = (SELECT min(started_at) FROM calls WHERE NOT is_pseudo),
        last_real = (SELECT max(started_at) FROM calls WHERE NOT is_pseudo),
        has_pseudo = EXISTS (SELECT 1 FROM calls WHERE is_pseudo),
        unattributed_any = EXISTS (SELECT 1 FROM calls WHERE campaign_id IS NULL),
        unattributed_real = EXISTS (SELECT 1 FROM calls WHERE campaign_id IS NULL AND NOT is_pseudo),
        updated_at = now()
    WHERE id;
END
$fn$;

REVOKE ALL ON FUNCTION calls_meta_recompute() FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_meta_apply() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        PERFORM calls_meta_recompute();
        RETURN NULL;
    END IF;
    UPDATE calls_meta m SET
        version = m.version + 1,
        first_call = LEAST(m.first_call, n.first_call),
        last_call = GREATEST(m.last_call, n.last_call),
        first_real = LEAST(m.first_real, n.first_real),
        last_real = GREATEST(m.last_real, n.last_real),
        has_pseudo = m.has_pseudo OR n.has_pseudo,
        unattributed_any = m.unattributed_any OR n.unattributed_any,
        unattributed_real = m.unattributed_real OR n.unattributed_real,
        updated_at = now()
    FROM (
        SELECT min(started_at) AS first_call, max(started_at) AS last_call,
               min(started_at) FILTER (WHERE NOT is_pseudo) AS first_real,
               max(started_at) FILTER (WHERE NOT is_pseudo) AS last_real,
               COALESCE(bool_or(is_pseudo), false) AS has_pseudo,
               COALESCE(bool_or(campaign_id IS NULL), false) AS unattributed_any,
               COALESCE(bool_or(campaign_id IS NULL AND NOT is_pseudo), false) AS unattributed_real
        FROM new_rows
    ) n
    WHERE m.id AND n.first_call IS NOT NULL;
    RETURN NULL;
END
$fn$;

REVOKE ALL ON FUNCTION calls_meta_apply() FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_meta_bump() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
BEGIN
    UPDATE calls_meta SET version = version + 1, updated_at = now() WHERE id;
    RETURN NULL;
END
$fn$;

REVOKE ALL ON FUNCTION calls_meta_bump() FROM PUBLIC;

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

    CREATE OR REPLACE TRIGGER calls_meta_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON calls_meta
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_guard();

    CREATE OR REPLACE TRIGGER calls_meta_on_insert AFTER INSERT ON calls
        REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_change AFTER UPDATE OR DELETE OR TRUNCATE ON calls
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_campaigns AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON campaigns
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_bump();
    CREATE OR REPLACE TRIGGER calls_meta_on_locations AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON locations
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_bump();

    INSERT INTO calls_meta (id) VALUES (true) ON CONFLICT (id) DO NOTHING;
    PERFORM calls_meta_recompute();

    PERFORM set_config('invo.rollup_rebuild', 'off', true);
END
$$;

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
REVOKE INSERT, DELETE, TRUNCATE ON calls_meta FROM pipeline_role;
