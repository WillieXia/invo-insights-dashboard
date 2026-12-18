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

CREATE OR REPLACE FUNCTION rollup_buckets() RETURNS TABLE (kind text, idx integer, name text)
LANGUAGE sql IMMUTABLE AS $fn$
    SELECT 'hour', i, format('h%s', lpad(i::text, 2, '0')) FROM generate_series(0, 23) i
    UNION ALL
    SELECT 'duration', i, format('d%s', lpad(i::text, 2, '0')) FROM generate_series(0, 48) i
    UNION ALL
    SELECT 'value', i, format('v%s', lpad(i::text, 2, '0')) FROM generate_series(0, 40) i
$fn$;

CREATE OR REPLACE FUNCTION rollup_source_columns() RETURNS text
LANGUAGE sql IMMUTABLE AS $fn$
    SELECT 'started_at, campaign_id, location_id, outcome, answered, agent_id, is_pseudo, revenue_usd, duration_seconds'
$fn$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = 'calls_daily' AND column_name = 'agent_id') THEN
        DROP TABLE calls_daily;
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS calls_daily (
    day date NOT NULL,
    campaign_id text,
    location_id text NOT NULL,
    outcome text,
    answered boolean NOT NULL,
    is_pseudo boolean NOT NULL,
    calls integer NOT NULL,
    revenue numeric NOT NULL,
    duration_seconds bigint NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS calls_daily_grain_idx ON calls_daily
    (day, campaign_id, location_id, outcome, answered, is_pseudo) NULLS NOT DISTINCT;

CREATE TABLE IF NOT EXISTS agents_daily (
    day date NOT NULL,
    agent_id text NOT NULL,
    campaign_id text,
    location_id text NOT NULL,
    outcome text,
    answered boolean NOT NULL,
    is_pseudo boolean NOT NULL,
    calls integer NOT NULL,
    revenue numeric NOT NULL,
    duration_seconds bigint NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS agents_daily_grain_idx ON agents_daily
    (day, agent_id, campaign_id, location_id, outcome, answered, is_pseudo) NULLS NOT DISTINCT;

DO $$
DECLARE
    b record;
    hours text;
    durations text;
    vals text;
BEGIN
    FOR b IN
        SELECT t.tbl, r.name
        FROM rollup_buckets() r
        CROSS JOIN (VALUES ('calls_daily'), ('agents_daily')) t(tbl)
        WHERE (t.tbl = 'calls_daily' OR r.kind = 'duration')
          AND NOT EXISTS (SELECT 1 FROM information_schema.columns c
                          WHERE c.table_schema = 'public' AND c.table_name = t.tbl AND c.column_name = r.name)
        ORDER BY t.tbl, r.kind, r.idx
    LOOP
        EXECUTE format('ALTER TABLE %I ADD COLUMN %I integer NOT NULL DEFAULT 0', b.tbl, b.name);
    END LOOP;
    SELECT string_agg(quote_ident(name), ' + ' ORDER BY idx) FILTER (WHERE kind = 'hour'),
           string_agg(quote_ident(name), ' + ' ORDER BY idx) FILTER (WHERE kind = 'duration'),
           string_agg(quote_ident(name), ' + ' ORDER BY idx) FILTER (WHERE kind = 'value')
    INTO hours, durations, vals
    FROM rollup_buckets();
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'calls_daily_buckets_add_up') THEN
        EXECUTE format(
            'ALTER TABLE calls_daily ADD CONSTRAINT calls_daily_buckets_add_up CHECK (%s = calls AND %s = calls '
            'AND (%s = 0 OR (outcome = ''booked'' AND %s <= calls)))',
            hours, durations, vals, vals
        );
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'agents_daily_buckets_add_up') THEN
        EXECUTE format('ALTER TABLE agents_daily ADD CONSTRAINT agents_daily_buckets_add_up CHECK (%s = calls)', durations);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS calls_meta (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    version bigint NOT NULL DEFAULT 0,
    first_call timestamptz,
    last_call timestamptz,
    first_real timestamptz,
    last_real timestamptz,
    real_calls bigint NOT NULL DEFAULT 0 CHECK (real_calls >= 0),
    pseudo_calls bigint NOT NULL DEFAULT 0 CHECK (pseudo_calls >= 0),
    unattributed_real_calls bigint NOT NULL DEFAULT 0 CHECK (unattributed_real_calls >= 0),
    unattributed_pseudo_calls bigint NOT NULL DEFAULT 0 CHECK (unattributed_pseudo_calls >= 0),
    has_pseudo boolean GENERATED ALWAYS AS (pseudo_calls > 0) STORED,
    unattributed_any boolean GENERATED ALWAYS AS (unattributed_real_calls + unattributed_pseudo_calls > 0) STORED,
    unattributed_real boolean GENERATED ALWAYS AS (unattributed_real_calls > 0) STORED,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS calls_started_at_call_id_idx ON calls (started_at DESC, call_id DESC);
CREATE INDEX IF NOT EXISTS calls_real_started_idx ON calls (started_at DESC, call_id DESC) WHERE NOT is_pseudo;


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

CREATE OR REPLACE FUNCTION rollup_upsert_sql(changed text) RETURNS text
LANGUAGE plpgsql STABLE SET search_path = public, pg_temp AS $fn$
DECLARE
    all_cols text;
    all_sums text;
    all_sets text;
    agent_cols text;
    agent_sums text;
    agent_sets text;
BEGIN
    SELECT string_agg(quote_ident(name), ', ' ORDER BY kind, idx),
           string_agg(format('COALESCE(sum(sign) FILTER (WHERE %s = %s), 0)', left(kind, 1) || 'b', idx), ', '
                      ORDER BY kind, idx),
           string_agg(format('%1$I = d.%1$I + EXCLUDED.%1$I', name), ', ' ORDER BY kind, idx),
           string_agg(quote_ident(name), ', ' ORDER BY kind, idx) FILTER (WHERE kind = 'duration'),
           string_agg(format('COALESCE(sum(sign) FILTER (WHERE db = %s), 0)', idx), ', ' ORDER BY kind, idx)
               FILTER (WHERE kind = 'duration'),
           string_agg(format('%1$I = d.%1$I + EXCLUDED.%1$I', name), ', ' ORDER BY kind, idx)
               FILTER (WHERE kind = 'duration')
    INTO all_cols, all_sums, all_sets, agent_cols, agent_sums, agent_sets
    FROM rollup_buckets();
    RETURN format($q$
        WITH s AS MATERIALIZED (
            SELECT (started_at AT TIME ZONE 'UTC')::date AS day, campaign_id, location_id, outcome, answered, agent_id,
                   is_pseudo, revenue_usd, duration_seconds, sign,
                   extract(hour FROM started_at AT TIME ZONE 'UTC')::int AS hb,
                   CASE WHEN duration_seconds < 60 THEN duration_seconds / 5
                        WHEN duration_seconds < 300 THEN 12 + (duration_seconds - 60) / 15
                        WHEN duration_seconds < 900 THEN 28 + (duration_seconds - 300) / 30
                        ELSE 48 END AS db,
                   CASE WHEN outcome = 'booked' AND revenue_usd IS NOT NULL
                        THEN least(floor(revenue_usd / 25), 40)::int END AS vb
            FROM (%1$s) c
        ), agents AS (
            INSERT INTO agents_daily AS d (day, agent_id, campaign_id, location_id, outcome, answered, is_pseudo,
                                           calls, revenue, duration_seconds, %5$s)
            SELECT day, agent_id, campaign_id, location_id, outcome, answered, is_pseudo, sum(sign),
                   COALESCE(sum(sign * revenue_usd), 0), sum(sign * duration_seconds), %6$s
            FROM s
            WHERE agent_id IS NOT NULL
            GROUP BY 1, 2, 3, 4, 5, 6, 7
            ORDER BY 1, 2, 3, 4, 5, 6, 7
            ON CONFLICT (day, agent_id, campaign_id, location_id, outcome, answered, is_pseudo)
            DO UPDATE SET calls = d.calls + EXCLUDED.calls, revenue = d.revenue + EXCLUDED.revenue,
                          duration_seconds = d.duration_seconds + EXCLUDED.duration_seconds, %7$s
        )
        INSERT INTO calls_daily AS d (day, campaign_id, location_id, outcome, answered, is_pseudo,
                                      calls, revenue, duration_seconds, %2$s)
        SELECT day, campaign_id, location_id, outcome, answered, is_pseudo, sum(sign),
               COALESCE(sum(sign * revenue_usd), 0), sum(sign * duration_seconds), %3$s
        FROM s
        GROUP BY 1, 2, 3, 4, 5, 6
        ORDER BY 1, 2, 3, 4, 5, 6
        ON CONFLICT (day, campaign_id, location_id, outcome, answered, is_pseudo)
        DO UPDATE SET calls = d.calls + EXCLUDED.calls, revenue = d.revenue + EXCLUDED.revenue,
                      duration_seconds = d.duration_seconds + EXCLUDED.duration_seconds, %4$s
    $q$, changed, all_cols, all_sums, all_sets, agent_cols, agent_sums, agent_sets);
END
$fn$;

REVOKE ALL ON FUNCTION rollup_upsert_sql(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION rollup_fill(changed text) RETURNS void
LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
BEGIN
    EXECUTE rollup_upsert_sql(changed);
END
$fn$;

REVOKE ALL ON FUNCTION rollup_fill(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_daily_apply() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
DECLARE
    cols constant text := rollup_source_columns();
    changed text;
    negative bigint;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        TRUNCATE calls_daily, agents_daily;
        RETURN NULL;
    ELSIF TG_OP = 'INSERT' THEN
        changed := format('SELECT %s, 1 AS sign FROM new_rows', cols);
    ELSIF TG_OP = 'DELETE' THEN
        changed := format('SELECT %s, -1 AS sign FROM old_rows', cols);
    ELSE
        changed := format(
            'SELECT %1$s, sum(sign)::int AS sign FROM (SELECT %1$s, 1 AS sign FROM new_rows '
            'UNION ALL SELECT %1$s, -1 FROM old_rows) x GROUP BY %1$s HAVING sum(sign) <> 0',
            cols
        );
    END IF;
    EXECUTE rollup_upsert_sql(changed);
    IF TG_OP <> 'INSERT' THEN
        EXECUTE format($q$
            WITH days AS (SELECT DISTINCT (started_at AT TIME ZONE 'UTC')::date AS day FROM (%s) s)
            SELECT (SELECT count(*) FROM calls_daily d JOIN days USING (day)
                    WHERE d.calls < 0 OR (d.calls = 0 AND (d.revenue <> 0 OR d.duration_seconds <> 0)))
                 + (SELECT count(*) FROM agents_daily d JOIN days USING (day)
                    WHERE d.calls < 0 OR (d.calls = 0 AND (d.revenue <> 0 OR d.duration_seconds <> 0)))
        $q$, changed) INTO negative;
        IF negative > 0 THEN
            RAISE EXCEPTION 'rollups no longer match calls for % groups; rebuild them with sql/02_rollup.sql',
                negative;
        END IF;
        EXECUTE format($q$
            WITH days AS (SELECT DISTINCT (started_at AT TIME ZONE 'UTC')::date AS day FROM (%s) s),
            gone AS (DELETE FROM agents_daily d WHERE d.calls = 0 AND d.day IN (SELECT day FROM days))
            DELETE FROM calls_daily d WHERE d.calls = 0 AND d.day IN (SELECT day FROM days)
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
    UPDATE calls_meta m SET
        version = m.version + 1,
        first_call = c.first_call,
        last_call = c.last_call,
        first_real = c.first_real,
        last_real = c.last_real,
        real_calls = c.real_calls,
        pseudo_calls = c.pseudo_calls,
        unattributed_real_calls = c.unattributed_real_calls,
        unattributed_pseudo_calls = c.unattributed_pseudo_calls,
        updated_at = now()
    FROM (
        SELECT min(started_at) AS first_call, max(started_at) AS last_call,
               min(started_at) FILTER (WHERE NOT is_pseudo) AS first_real,
               max(started_at) FILTER (WHERE NOT is_pseudo) AS last_real,
               count(*) FILTER (WHERE NOT is_pseudo) AS real_calls,
               count(*) FILTER (WHERE is_pseudo) AS pseudo_calls,
               count(*) FILTER (WHERE campaign_id IS NULL AND NOT is_pseudo) AS unattributed_real_calls,
               count(*) FILTER (WHERE campaign_id IS NULL AND is_pseudo) AS unattributed_pseudo_calls
        FROM calls
    ) c
    WHERE m.id;
END
$fn$;

REVOKE ALL ON FUNCTION calls_meta_recompute() FROM PUBLIC;

CREATE OR REPLACE FUNCTION calls_meta_apply() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
DECLARE
    cols constant text := 'started_at, is_pseudo, campaign_id';
    changed text;
    unchanged boolean;
    d record;
    m record;
    new_real bigint;
    new_pseudo bigint;
    new_first_real timestamptz;
    new_last_real timestamptz;
    new_first timestamptz;
    new_last timestamptz;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        UPDATE calls_meta SET version = version + 1, first_call = NULL, last_call = NULL, first_real = NULL,
            last_real = NULL, real_calls = 0, pseudo_calls = 0, unattributed_real_calls = 0,
            unattributed_pseudo_calls = 0, updated_at = now()
        WHERE id;
        RETURN NULL;
    ELSIF TG_OP = 'INSERT' THEN
        changed := format('SELECT %s, 1 AS sign FROM new_rows', cols);
    ELSIF TG_OP = 'DELETE' THEN
        changed := format('SELECT %s, -1 AS sign FROM old_rows', cols);
    ELSE
        EXECUTE format('SELECT NOT EXISTS (SELECT %1$s FROM new_rows EXCEPT ALL SELECT %1$s FROM old_rows)', cols)
            INTO unchanged;
        IF unchanged THEN
            RETURN NULL;
        END IF;
        changed := format('SELECT %1$s, 1 AS sign FROM new_rows UNION ALL SELECT %1$s, -1 FROM old_rows', cols);
    END IF;
    EXECUTE format($q$
        SELECT count(*) AS changed_rows,
               COALESCE(sum(sign) FILTER (WHERE NOT is_pseudo), 0) AS real_calls,
               COALESCE(sum(sign) FILTER (WHERE is_pseudo), 0) AS pseudo_calls,
               COALESCE(sum(sign) FILTER (WHERE campaign_id IS NULL AND NOT is_pseudo), 0) AS unattributed_real,
               COALESCE(sum(sign) FILTER (WHERE campaign_id IS NULL AND is_pseudo), 0) AS unattributed_pseudo,
               min(started_at) FILTER (WHERE sign > 0) AS added_first,
               max(started_at) FILTER (WHERE sign > 0) AS added_last,
               min(started_at) FILTER (WHERE sign > 0 AND NOT is_pseudo) AS added_first_real,
               max(started_at) FILTER (WHERE sign > 0 AND NOT is_pseudo) AS added_last_real,
               min(started_at) FILTER (WHERE sign < 0) AS removed_first,
               max(started_at) FILTER (WHERE sign < 0) AS removed_last,
               min(started_at) FILTER (WHERE sign < 0 AND NOT is_pseudo) AS removed_first_real,
               max(started_at) FILTER (WHERE sign < 0 AND NOT is_pseudo) AS removed_last_real
        FROM (%s) s
    $q$, changed) INTO d;
    IF d.changed_rows = 0 THEN
        RETURN NULL;
    END IF;

    SELECT * INTO m FROM calls_meta WHERE id FOR UPDATE;
    new_real := m.real_calls + d.real_calls;
    new_pseudo := m.pseudo_calls + d.pseudo_calls;
    IF new_real < 0 OR new_pseudo < 0 OR m.unattributed_real_calls + d.unattributed_real < 0
       OR m.unattributed_pseudo_calls + d.unattributed_pseudo < 0 THEN
        RAISE WARNING 'calls_meta no longer matched calls; recomputed it from calls';
        PERFORM calls_meta_recompute();
        RETURN NULL;
    END IF;

    IF new_real = 0 THEN
        new_first_real := NULL;
        new_last_real := NULL;
    ELSIF d.removed_first_real <= m.first_real OR d.removed_last_real >= m.last_real THEN
        SELECT min(c.started_at), max(c.started_at) INTO new_first_real, new_last_real FROM calls c WHERE NOT c.is_pseudo;
    ELSE
        new_first_real := LEAST(m.first_real, d.added_first_real);
        new_last_real := GREATEST(m.last_real, d.added_last_real);
    END IF;

    IF new_pseudo = 0 THEN
        new_first := new_first_real;
        new_last := new_last_real;
    ELSIF d.removed_first <= m.first_call OR d.removed_last >= m.last_call THEN
        SELECT min(c.started_at), max(c.started_at) INTO new_first, new_last FROM calls c;
    ELSE
        new_first := LEAST(m.first_call, d.added_first);
        new_last := GREATEST(m.last_call, d.added_last);
    END IF;

    UPDATE calls_meta SET
        version = version + 1,
        first_call = new_first,
        last_call = new_last,
        first_real = new_first_real,
        last_real = new_last_real,
        real_calls = new_real,
        pseudo_calls = new_pseudo,
        unattributed_real_calls = unattributed_real_calls + d.unattributed_real,
        unattributed_pseudo_calls = unattributed_pseudo_calls + d.unattributed_pseudo,
        updated_at = now()
    WHERE id;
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

    CREATE OR REPLACE TRIGGER agents_daily_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON agents_daily
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_guard();

    IF NOT EXISTS (SELECT 1 FROM calls_daily)
       OR (NOT EXISTS (SELECT 1 FROM agents_daily) AND EXISTS (SELECT 1 FROM calls WHERE agent_id IS NOT NULL)) THEN
        TRUNCATE calls_daily, agents_daily;
        EXECUTE rollup_upsert_sql(format('SELECT %s, 1 AS sign FROM calls', rollup_source_columns()));
    END IF;

    CREATE OR REPLACE TRIGGER calls_meta_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON calls_meta
        FOR EACH STATEMENT EXECUTE FUNCTION calls_daily_guard();

    CREATE OR REPLACE TRIGGER calls_meta_on_insert AFTER INSERT ON calls
        REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_delete AFTER DELETE ON calls
        REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_update AFTER UPDATE ON calls
        REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_truncate AFTER TRUNCATE ON calls
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_apply();
    CREATE OR REPLACE TRIGGER calls_meta_on_campaigns AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON campaigns
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_bump();
    CREATE OR REPLACE TRIGGER calls_meta_on_locations AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON locations
        FOR EACH STATEMENT EXECUTE FUNCTION calls_meta_bump();

    INSERT INTO calls_meta (id) VALUES (true) ON CONFLICT (id) DO NOTHING;
    IF FOUND THEN
        PERFORM calls_meta_recompute();
    END IF;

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
    caller_number_hash text,
    campaign_id text,
    location_id text,
    outcome text,
    answered boolean,
    revenue_usd numeric(10, 2),
    is_pseudo boolean,
    PRIMARY KEY (include_pseudo, started_at, call_id)
);

CREATE TABLE IF NOT EXISTS call_journey_state (
    built_at timestamptz NOT NULL,
    follow_up_days integer NOT NULL
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'call_journey'
                     AND column_name = 'caller_number_hash') THEN
        ALTER TABLE call_journey
            ADD COLUMN caller_number_hash text,
            ADD COLUMN campaign_id text,
            ADD COLUMN location_id text,
            ADD COLUMN outcome text,
            ADD COLUMN answered boolean,
            ADD COLUMN revenue_usd numeric(10, 2),
            ADD COLUMN is_pseudo boolean;
        DELETE FROM call_journey_state;
    END IF;
END
$$;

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
REVOKE INSERT, DELETE, TRUNCATE ON agents_daily FROM pipeline_role;
REVOKE INSERT, DELETE, TRUNCATE ON calls_meta FROM pipeline_role;
GRANT MAINTAIN ON call_journey TO pipeline_role;
