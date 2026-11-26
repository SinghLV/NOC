"""SQL constraint checks; each test is rolled back by the shared fixture."""
import psycopg2
import pytest


def test_invalid_operations_are_rejected(cursor):
    """Exercise FK, uniqueness, check and composite primary-key constraints."""
    cursor.execute("SELECT device_id,mac_address FROM device_interface WHERE mac_address IS NOT NULL LIMIT 1")
    device_id, mac = cursor.fetchone()
    cursor.execute("SELECT link_id,vlan_id FROM link_vlan LIMIT 1")
    pair = cursor.fetchone()
    cursor.execute("SELECT metric_id FROM monitoring_metric LIMIT 1")
    metric_id = cursor.fetchone()[0]
    invalid = [
        ("INSERT INTO device_interface(device_id,interface_name) VALUES (2147483000,'bad')", None),
        ("INSERT INTO device_interface(device_id,interface_name,mac_address) VALUES (%s,'duplicate',%s)", (device_id, mac)),
        ("INSERT INTO vlan(vlan_name,vlan_number) SELECT 'duplicate',vlan_number FROM vlan LIMIT 1", None),
        ("INSERT INTO network_link(source_device_id,target_device_id) VALUES (%s,%s)", (device_id, device_id)),
        ("INSERT INTO link_vlan(link_id,vlan_id) VALUES (%s,%s)", pair),
        ("INSERT INTO monitoring_metric(device_id,metric_type) VALUES (2147483000,'cpu_percent')", None),
        ("INSERT INTO alert(metric_id,severity) VALUES (2147483000,'WARNING')", None),
        ("INSERT INTO alert(metric_id,severity) VALUES (%s,'INVALID')", (metric_id,)),
        ("DELETE FROM network_device WHERE device_id=%s", (device_id,)),
    ]
    for sql, params in invalid:
        with pytest.raises(psycopg2.Error):
            cursor.execute(sql, params or ())
        cursor.connection.rollback()
        cursor.connection.autocommit = False


def test_empty_incident_is_rejected_by_application():
    """The app must require selected alerts before it begins an incident transaction."""
    from modules.data_access import create_incident_for_alerts
    with pytest.raises(ValueError, match="Select at least one alert"):
        create_incident_for_alerts("empty", "LOW", [])


def test_valid_insert_succeeds(cursor):
    cursor.execute("INSERT INTO network_device(device_name,device_type,status) VALUES ('test-valid','router','UP') RETURNING device_id")
    assert cursor.fetchone()[0] > 0
