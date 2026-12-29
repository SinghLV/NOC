"""Query Builder, read-only SQL Console and Sandbox mode."""
import psycopg2
import pytest
from modules import data_access as db
from modules import sql_guard


@pytest.mark.parametrize("text", [
    "SELECT * FROM alert WHERE message LIKE '%cpu%'",
    "WITH x AS (SELECT 1 AS n) SELECT * FROM x;",
    "-- comment\nEXPLAIN SELECT * FROM vlan",
    "TABLE vlan",
])
def test_console_accepts_read_only_sql(text):
    assert sql_guard.readonly_statement(text)


@pytest.mark.parametrize("text", [
    "DELETE FROM alert",
    "WITH d AS (DELETE FROM alert RETURNING *) SELECT * FROM d",
    "SELECT 1; SELECT 2",
    "COMMIT",
    "SELECT pg_terminate_backend(1)",
    "",
])
def test_console_rejects_everything_else(text):
    with pytest.raises(ValueError):
        sql_guard.readonly_statement(text)


@pytest.mark.parametrize("text", ["COMMIT", "BEGIN", "DROP TABLE vlan", "COPY vlan TO STDOUT", "SELECT setval('x', 1)",
                                  "SET default_transaction_read_only = off", ";".join(["SELECT 1"] * 11)])
def test_sandbox_rejects_statements_a_rollback_cannot_undo(text):
    with pytest.raises(ValueError):
        sql_guard.sandbox_statements(text)


def test_read_only_transaction_refuses_writes_the_guard_might_miss(cursor):
    cursor.execute("SET TRANSACTION READ ONLY")
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        cursor.execute("WITH d AS (DELETE FROM alert RETURNING *) SELECT COUNT(*) FROM d")


def test_readonly_role_can_only_select(cursor):
    cursor.execute("SELECT has_table_privilege('noc_readonly', 'alert', 'SELECT'), "
                   "has_table_privilege('noc_readonly', 'alert', 'INSERT'), "
                   "has_table_privilege('noc_readonly', 'audit_log', 'DELETE')")
    assert cursor.fetchone() == (True, False, False)
    cursor.execute("SELECT unnest(setconfig) FROM pg_db_role_setting WHERE setrole = 'noc_readonly'::regrole")
    assert "default_transaction_read_only=on" in {row[0] for row in cursor.fetchall()}


def test_builder_composes_quoted_names_and_bound_values(cursor):
    names = ["metric_id", "device_id", "metric_type", "metric_value", "recorded_at"]
    query_sql, params = db.build_query(
        "monitoring_metric", names, filters=[("metric_type", "=", "cpu_percent"), ("device_id", "in list", "1, 2")],
        group_by=["device_id"], aggregate=("MAX", "metric_value"), order_by="max_metric_value", descending=True, limit=5)
    text = query_sql.as_string(cursor.connection)
    assert text == ('SELECT "device_id", MAX("metric_value") AS "max_metric_value" FROM "monitoring_metric" '
                    'WHERE "metric_type" = %s AND "device_id" IN %s GROUP BY "device_id" '
                    'ORDER BY "max_metric_value" DESC LIMIT %s')
    assert params == ("cpu_percent", ("1", "2"), 5)
    cursor.execute(query_sql, params)
    rows = cursor.fetchall()
    assert {row[0] for row in rows} == {1, 2} and rows[0][1] >= rows[1][1]  # both routers, highest peak first


@pytest.mark.parametrize("kwargs", [
    {"columns": ["device_id; DROP TABLE vlan"]},
    {"filters": [("metric_type", "OR 1=1 --", "x")]},
    {"aggregate": ("pg_sleep", "metric_value")},
    {"group_by": ["device_id"]},
])
def test_builder_rejects_unknown_names(kwargs):
    with pytest.raises(ValueError):
        db.build_query("monitoring_metric", ["device_id", "metric_type", "metric_value"], **kwargs)


def test_builder_rejects_tables_outside_the_allowlist():
    with pytest.raises(ValueError):
        db.build_query("pg_authid", ["rolname"])


def test_sandbox_shows_trigger_effect_then_rolls_back(app_db):
    before = db.query(db.ADDON_SQL["table_counts"])
    steps, inside, after = db.run_sandbox(
        "INSERT INTO monitoring_metric (device_id, metric_type, metric_value) VALUES (1, 'cpu_percent', 97);"
        "SELECT severity FROM alert ORDER BY alert_id DESC LIMIT 1")
    assert steps[0].rowcount == 1 and steps[1].result.iloc[0, 0] == "CRITICAL"
    alerts_inside = inside.set_index("table_name").loc["alert", "row_count"]
    assert alerts_inside == before.set_index("table_name").loc["alert", "row_count"] + 1
    assert after.equals(before)


def test_sandbox_stops_at_an_error_and_still_rolls_back(app_db):
    before = db.query(db.ADDON_SQL["table_counts"])
    steps, _, after = db.run_sandbox("DELETE FROM link_vlan; INSERT INTO vlan (vlan_name, vlan_number) VALUES ('x', 10)")
    assert steps[0].rowcount > 0 and isinstance(steps[1].error, psycopg2.errors.UniqueViolation)
    assert after.equals(before)


def test_console_runs_read_only(app_db):
    df, truncated = db.run_console("SELECT current_setting('transaction_read_only') AS ro")
    assert df.iloc[0, 0] == "on" and not truncated
    with pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        db.run_console("SELECT nextval(pg_get_serial_sequence('vlan', 'vlan_id'))")
