"""Run each named report query from db/queries.sql against the seeded test database."""
import pytest
from modules.data_access import INDEX_DEMO_ID, named_queries, report_queries


def test_queries_file_has_ten_reports_with_explanations():
    reports = report_queries()
    assert [r.query_id for r in reports] == [str(n) for n in range(1, 11)]
    assert all(r.title and r.explanation and r.sql for r in reports)


@pytest.mark.parametrize("report", report_queries(), ids=lambda r: f"Q{r.query_id}")
def test_report_query_returns_rows(cursor, report):
    params = ()
    if "%s" in report.sql:
        cursor.execute("SELECT incident_id FROM incident ORDER BY incident_id LIMIT 1")
        params = cursor.fetchone()
        assert params, "The seed must create incidents for the incident trace report."
    cursor.execute(report.sql, params)
    assert cursor.fetchall(), f"Query {report.query_id} should return rows on seeded data."


def test_latest_reading_lookup_uses_device_time_index(cursor):
    demo = named_queries()[INDEX_DEMO_ID]
    cursor.execute("EXPLAIN " + demo.sql, (1,))
    plan = "\n".join(row[0] for row in cursor.fetchall())
    assert "idx_metric_device_time" in plan
