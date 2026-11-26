"""Trigger behavior checks."""


def test_metric_trigger_thresholds(cursor):
    cursor.execute("SELECT device_id FROM network_device ORDER BY device_id LIMIT 1")
    device_id = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM alert")
    before = cursor.fetchone()[0]
    cursor.execute("INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,'cpu_percent',91) RETURNING metric_id", (device_id,))
    metric_id = cursor.fetchone()[0]
    cursor.execute("SELECT severity FROM alert WHERE metric_id=%s", (metric_id,))
    assert cursor.fetchall() == [("CRITICAL",)]
    cursor.execute("INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,'cpu_percent',50) RETURNING metric_id", (device_id,))
    metric_id = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM alert WHERE metric_id=%s", (metric_id,))
    assert cursor.fetchone()[0] == 0
    cursor.execute("SELECT COUNT(*) FROM alert")
    assert cursor.fetchone()[0] == before + 1


def test_resolving_incident_stamps_time_and_resolves_alerts(cursor):
    cursor.execute("SELECT incident_id FROM incident WHERE incident_status IN ('OPEN','IN_PROGRESS') LIMIT 1")
    row = cursor.fetchone()
    if row is None:
        cursor.execute("INSERT INTO incident(description,priority,incident_status) VALUES ('trigger test','LOW','OPEN') RETURNING incident_id")
        incident_id = cursor.fetchone()[0]
        cursor.execute("SELECT alert_id FROM alert WHERE incident_id IS NULL LIMIT 1")
        alert = cursor.fetchone()
        if alert is None:
            cursor.execute("SELECT device_id FROM network_device LIMIT 1"); device_id=cursor.fetchone()[0]
            cursor.execute("INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,'cpu_percent',91) RETURNING metric_id",(device_id,)); metric_id=cursor.fetchone()[0]
            cursor.execute("SELECT alert_id FROM alert WHERE metric_id=%s",(metric_id,)); alert=cursor.fetchone()
        cursor.execute("UPDATE alert SET incident_id=%s WHERE alert_id=%s",(incident_id,alert[0]))
    else:
        incident_id = row[0]
    cursor.execute("UPDATE incident SET incident_status='RESOLVED' WHERE incident_id=%s",(incident_id,))
    cursor.execute("SELECT resolved_at FROM incident WHERE incident_id=%s",(incident_id,)); assert cursor.fetchone()[0] is not None
    cursor.execute("SELECT COUNT(*) FROM alert WHERE incident_id=%s AND alert_status<>'RESOLVED'",(incident_id,)); assert cursor.fetchone()[0] == 0
