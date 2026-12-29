"""Analytics Studio charts and Report Center exports."""
import io
import zipfile
from datetime import timedelta

import openpyxl
import pandas as pd
import plotly.graph_objects as go
import pytest
from modules import charts, data_access as db, report_export as rx


@pytest.mark.parametrize("preset", db.ANALYTICS_PRESETS, ids=lambda p: p.name)
def test_every_preset_query_returns_rows_and_draws(cursor, preset):
    cursor.execute(preset.sql)
    df = db.frame(cursor)
    assert not df.empty
    assert isinstance(charts.make_chart(df, preset.chart, preset.x, preset.y, preset.color), go.Figure)


SAMPLE = pd.DataFrame({"device": ["a", "a", "b", "c"], "severity": ["WARNING", "CRITICAL", "WARNING", "INFO"],
                       "alerts": [3, 1, 2, 5]})


@pytest.mark.parametrize("chart", charts.CHART_TYPES)
def test_every_chart_type_draws_with_two_dimensions(chart):
    assert isinstance(charts.make_chart(SAMPLE, chart, "device", "alerts", "severity"), go.Figure)


@pytest.mark.parametrize("chart", sorted(charts.NEEDS_SECOND_DIMENSION))
def test_charts_that_need_two_dimensions_say_so(chart):
    with pytest.raises(ValueError, match="second dimension"):
        charts.make_chart(SAMPLE, chart, "device", "alerts")


def test_chart_explains_when_category_and_value_are_the_same_column():
    with pytest.raises(ValueError, match="differs from the value column"):
        charts.make_chart(SAMPLE, "Bar", "alerts", "alerts")
    assert isinstance(charts.make_chart(SAMPLE, "Histogram", "alerts", "alerts"), go.Figure)


def test_chart_rejects_a_text_value_column():
    with pytest.raises(ValueError, match="not numeric"):
        charts.make_chart(SAMPLE, "Bar", "device", "severity")


def _sections():
    tricky = pd.DataFrame({
        "name": ["<script>alert(1)</script>", "fw-edge-01"],
        "opened_at": pd.to_datetime(["2026-11-30 10:00", "2026-11-30 11:30"]).tz_localize("Asia/Kolkata"),
        "resolution_time": [timedelta(hours=4), None],
    })
    return [rx.Section("Tricky values", "SELECT 1", tricky), rx.Section("Empty", None, pd.DataFrame({"x": []}))]


@pytest.mark.parametrize("fmt,magic,extension", [
    ("PDF", b"%PDF", "pdf"), ("Excel", b"PK", "xlsx"), ("CSV", b"PK", "zip"), ("HTML", b"<!doctype html>", "html")])
def test_every_export_format_builds(fmt, magic, extension):
    chart = rx.chart_png(pd.DataFrame({"k": ["a", "b"], "v": [1, 2]}), "k", "v", "chart")
    payload, name, _ = rx.build(fmt, "Test report", _sections(), [("chart", chart)], {"generated": "now"})
    assert payload.startswith(magic) and name == f"test_report.{extension}"


def test_excel_keeps_timezone_aware_times_and_durations():
    payload, _, _ = rx.build("Excel", "t", _sections(), [], {})
    sheet = openpyxl.load_workbook(io.BytesIO(payload))["1 Tricky values"]
    assert [c.value for c in sheet[2]] == ["<script>alert(1)</script>", "2026-11-30 10:00", "4:00:00"]


def test_html_escapes_cell_values():
    payload, _, _ = rx.build("HTML", "t", _sections(), [], {})
    assert b"<script>alert(1)</script>" not in payload and b"&lt;script&gt;" in payload


def test_csv_of_several_sections_is_a_zip_with_sql():
    payload, _, _ = rx.build("CSV", "t", _sections(), [], {})
    assert zipfile.ZipFile(io.BytesIO(payload)).namelist() == ["01_tricky_values.csv", "01_tricky_values.sql", "02_empty.csv"]


def test_status_report_sections_all_run(cursor):
    for title, (kind, key) in db.STATUS_REPORT_SECTIONS.items():
        sql_text = db.REPORT_SQL[key] if kind == "sql" else db.named_queries()[key].sql
        cursor.execute(sql_text)
        assert cursor.description, title


def test_period_analysis_queries_and_report_sections_run(cursor):
    from datetime import datetime, timezone, timedelta

    end_ts = datetime.now(timezone.utc)
    start_ts = end_ts - timedelta(days=365)

    cursor.execute(db.ANALYSIS_SQL["period_summary"], (start_ts, end_ts) * 5)
    assert cursor.description

    cursor.execute(db.ANALYSIS_SQL["period_trend"], ("month", start_ts, end_ts))
    assert cursor.description

    cursor.execute(db.ANALYSIS_SQL["period_severity_counts"], (start_ts, end_ts))
    assert cursor.description

    cursor.execute(db.ANALYSIS_SQL["period_status_counts"], (start_ts, end_ts))
    assert cursor.description

    cursor.execute(db.ANALYSIS_SQL["period_device_resource_matrix"], (start_ts, end_ts))
    assert cursor.description

    cursor.execute(db.ANALYSIS_SQL["filter_options"])
    assert cursor.description

    for title, key in db.PERIOD_REPORT_SECTIONS.items():
        cursor.execute(db.ANALYSIS_SQL[key], (start_ts, end_ts))
        assert cursor.description, title


def test_dynamic_period_query_filters(app_db):
    from datetime import datetime, timezone, timedelta

    end_ts = datetime.now(timezone.utc)
    start_ts = end_ts - timedelta(days=365)
    sql_text, df = db.query_period_alerts(
        start_ts, end_ts,
        resources=["cpu_percent"],
        severities=["CRITICAL", "WARNING"],
        limit=50,
    )
    assert "cpu_percent" in sql_text
    assert set(df.columns) >= {"alert_id", "device_name", "vendor", "model", "resource", "severity"}
