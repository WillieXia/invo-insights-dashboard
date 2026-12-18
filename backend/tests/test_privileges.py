import pytest

from app.db import get_pool

PIPELINE_ALLOWED = ("SELECT", "INSERT", "DELETE", "TRUNCATE")
TABLES = [(schema, name) for schema in ("public", "raw") for name in ("calls", "campaigns", "locations")]
TABLE_PRIVILEGE = (
    "SELECT has_table_privilege('pipeline_role', c.oid, %s) FROM pg_class c "
    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relname = %s"
)


def scalar(sql, params=()):
    with get_pool().connection() as conn:
        row = conn.execute(sql, params).fetchone()
        return next(iter(row.values()))


@pytest.mark.parametrize("table", TABLES, ids=".".join)
@pytest.mark.parametrize("privilege", PIPELINE_ALLOWED)
def test_pipeline_can_replace_rows(client, table, privilege):
    assert scalar(TABLE_PRIVILEGE, (privilege, *table))


@pytest.mark.parametrize("table", TABLES, ids=".".join)
def test_pipeline_cannot_update_rows(client, table):
    assert scalar(TABLE_PRIVILEGE, ("UPDATE", *table)) is False


@pytest.mark.parametrize("schema", ("public", "raw"))
def test_pipeline_cannot_create_objects(client, schema):
    assert not scalar("SELECT has_schema_privilege('pipeline_role', %s, 'CREATE')", (schema,))


def test_pipeline_can_log_in_but_is_not_privileged(client):
    assert scalar(
        "SELECT rolcanlogin AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb "
        "FROM pg_roles WHERE rolname = 'pipeline_role'"
    )


def test_pipeline_cannot_write_server_files(client):
    assert not scalar("SELECT pg_has_role('pipeline_role', 'pg_write_server_files', 'USAGE')")


def test_dashboard_cannot_see_raw(client):
    assert not scalar("SELECT has_schema_privilege('dashboard_role', 'raw', 'USAGE')")


def test_future_public_tables_are_readable_by_the_dashboard(client):
    assert scalar(
        "SELECT EXISTS (SELECT 1 FROM pg_default_acl d JOIN pg_namespace n ON n.oid = d.defaclnamespace "
        "WHERE n.nspname = 'public' AND d.defaclobjtype = 'r' "
        "AND array_to_string(d.defaclacl, ',') LIKE '%%dashboard_role=r/%%')"
    )


@pytest.mark.parametrize("table", ("public.calls_daily", "public.agents_daily", "public.calls_meta"))
@pytest.mark.parametrize("privilege", ("INSERT", "UPDATE", "DELETE", "TRUNCATE"))
def test_dashboard_can_only_read_the_rollup(client, table, privilege):
    assert scalar("SELECT has_table_privilege('dashboard_role', %s, 'SELECT')", (table,))
    assert not scalar("SELECT has_table_privilege('dashboard_role', %s, %s)", (table, privilege))


@pytest.mark.parametrize("table", ("public.calls_daily", "public.agents_daily", "public.calls_meta"))
@pytest.mark.parametrize("privilege", ("INSERT", "UPDATE", "DELETE", "TRUNCATE"))
def test_only_the_triggers_write_the_rollup(client, table, privilege):
    assert scalar("SELECT has_table_privilege('pipeline_role', %s, 'SELECT')", (table,))
    assert not scalar("SELECT has_table_privilege('pipeline_role', %s, %s)", (table, privilege))
