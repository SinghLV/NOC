"""Run each report query against the seeded test database."""
import pytest
from modules.data_access import report_queries


@pytest.mark.parametrize("title,description,sql,analyze", report_queries())
def test_report_query_runs(cursor, title, description, sql, analyze):
    params = ()
    if "%s" in sql:
        cursor.execute("SELECT incident_id FROM incident ORDER BY incident_id LIMIT 1")
        row = cursor.fetchone()
        if row is None:
            pytest.skip("Seed an incident for the incident trace report.")
        params = row
    cursor.execute(sql, params)
    cursor.fetchall()
