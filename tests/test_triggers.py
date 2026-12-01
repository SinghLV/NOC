"""Trigger behavior checks; every test is rolled back by the shared fixture."""
import pytest

# (metric type, value, expected alert severity or None) at and just below every threshold.
THRESHOLD_CASES = [
    ("cpu_percent", 79.99, None), ("cpu_percent", 80, "WARNING"), ("cpu_percent", 90, "CRITICAL"),
    ("memory_percent", 84.99, None), ("memory_percent", 85, "WARNING"), ("memory_percent", 95, "CRITICAL"),
    ("latency_ms", 99.99, None), ("latency_ms", 100, "WARNING"), ("latency_ms", 250, "CRITICAL"),
    ("packet_loss_percent", 1.99, None), ("packet_loss_percent", 2, "WARNING"), ("packet_loss_percent", 5, "CRITICAL"),
    ("bandwidth_mbps", 100000, None),  # bandwidth never alerts
]


def _insert_metric(cursor, metric_type, value):
    cursor.execute("SELECT device_id FROM network_device ORDER BY device_id LIMIT 1")
    device_id = cursor.fetchone()[0]
    cursor.execute(
        "INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,%s,%s) RETURNING metric_id",
        (device_id, metric_type, value),
    )
    return cursor.fetchone()[0]


@pytest.mark.parametrize("metric_type,value,expected", THRESHOLD_CASES)
def test_metric_trigger_raises_one_alert_with_right_severity(cursor, metric_type, value, expected):
    cursor.execute("SELECT COUNT(*) FROM alert")
    before = cursor.fetchone()[0]
    metric_id = _insert_metric(cursor, metric_type, value)
    cursor.execute("SELECT severity, alert_status, message FROM alert WHERE metric_id=%s", (metric_id,))
    rows = cursor.fetchall()
    cursor.execute("SELECT COUNT(*) FROM alert")
    after = cursor.fetchone()[0]
    if expected is None:
        assert rows == [] and after == before
    else:
        assert [(sev, status) for sev, status, _ in rows] == [(expected, "OPEN")]
        assert metric_type in rows[0][2] and after == before + 1


def test_resolving_incident_stamps_time_and_resolves_alerts(cursor):
    metric_id = _insert_metric(cursor, "cpu_percent", 95)
    cursor.execute("INSERT INTO incident(description,priority,incident_status) VALUES ('trigger test','LOW','OPEN') RETURNING incident_id")
    incident_id = cursor.fetchone()[0]
    cursor.execute("UPDATE alert SET incident_id=%s WHERE metric_id=%s", (incident_id, metric_id))
    cursor.execute("UPDATE incident SET incident_status='RESOLVED' WHERE incident_id=%s", (incident_id,))
    cursor.execute("SELECT resolved_at FROM incident WHERE incident_id=%s", (incident_id,))
    assert cursor.fetchone()[0] is not None
    cursor.execute("SELECT alert_status FROM alert WHERE incident_id=%s", (incident_id,))
    assert cursor.fetchall() == [("RESOLVED",)]


def test_explicit_resolved_at_is_kept(cursor):
    cursor.execute(
        "INSERT INTO incident(description,priority,incident_status,opened_at) "
        "VALUES ('explicit time','LOW','OPEN', now() - interval '3 hours') RETURNING incident_id"
    )
    incident_id = cursor.fetchone()[0]
    cursor.execute(
        "UPDATE incident SET incident_status='RESOLVED', resolved_at = opened_at + interval '90 minutes' WHERE incident_id=%s",
        (incident_id,),
    )
    cursor.execute("SELECT resolution_time FROM v_incident_resolution_time WHERE incident_id=%s", (incident_id,))
    assert cursor.fetchone()[0].total_seconds() == 90 * 60
