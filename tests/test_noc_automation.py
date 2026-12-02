"""NOC automation: device status follows alerts, response-time (SLA) breaches, and the live telemetry simulator."""
import random

from psycopg2.extras import execute_values

from modules import data_access as db, simulator


def _device(cursor, name):
    cursor.execute("SELECT device_id, status FROM network_device WHERE device_name = %s", (name,))
    return cursor.fetchone()


def _reading(cursor, device_id, metric, value, minutes_ago=0):
    cursor.execute(
        "INSERT INTO monitoring_metric (device_id, metric_type, metric_value, recorded_at) "
        "VALUES (%s, %s, %s, now() - make_interval(mins => %s)) RETURNING metric_id",
        (device_id, metric, value, minutes_ago))
    metric_id = cursor.fetchone()[0]
    cursor.execute("SELECT alert_id FROM alert WHERE metric_id = %s", (metric_id,))
    return cursor.fetchone()[0]


def test_critical_alert_degrades_an_up_device_but_a_warning_does_not(cursor):
    device_id, status = _device(cursor, "core-rtr-01")
    assert status == "UP"
    _reading(cursor, device_id, "cpu_percent", 85)  # warning
    assert _device(cursor, "core-rtr-01")[1] == "UP"
    _reading(cursor, device_id, "cpu_percent", 97)  # critical
    assert _device(cursor, "core-rtr-01")[1] == "DEGRADED"


def test_down_and_maintenance_devices_keep_their_status(cursor):
    for name, status in (("dist-sw-03", "DOWN"), ("access-sw-03", "MAINTENANCE")):
        device_id, before = _device(cursor, name)
        assert before == status
        _reading(cursor, device_id, "memory_percent", 99)
        assert _device(cursor, name)[1] == status


def test_resolving_the_last_critical_alert_brings_the_device_back_up(cursor):
    device_id, _ = _device(cursor, "core-rtr-01")
    alert_id = _reading(cursor, device_id, "latency_ms", 300)
    assert _device(cursor, "core-rtr-01")[1] == "DEGRADED"
    cursor.execute("INSERT INTO incident (description, priority, incident_status) VALUES ('test', 'HIGH', 'OPEN') "
                   "RETURNING incident_id")
    incident_id = cursor.fetchone()[0]
    cursor.execute("UPDATE alert SET incident_id = %s WHERE alert_id = %s", (incident_id, alert_id))
    cursor.execute("UPDATE incident SET incident_status = 'RESOLVED' WHERE incident_id = %s", (incident_id,))
    assert _device(cursor, "core-rtr-01")[1] == "UP"


def test_sla_breach_appears_after_the_target_and_clears_when_acknowledged(cursor):
    device_id, _ = _device(cursor, "core-rtr-02")
    late = _reading(cursor, device_id, "cpu_percent", 95, minutes_ago=20)   # critical target is 15 min
    fresh = _reading(cursor, device_id, "cpu_percent", 96, minutes_ago=5)
    warning = _reading(cursor, device_id, "cpu_percent", 82, minutes_ago=20)  # warning target is 60 min
    cursor.execute("SELECT alert_id FROM v_sla_breaches")
    breached = {row[0] for row in cursor.fetchall()}
    assert late in breached and fresh not in breached and warning not in breached
    cursor.execute("UPDATE alert SET alert_status = 'ACKNOWLEDGED' WHERE alert_id = %s", (late,))
    cursor.execute("SELECT COUNT(*) FROM v_sla_breaches WHERE alert_id = %s", (late,))
    assert cursor.fetchone()[0] == 0


def test_simulator_generates_plausible_readings_and_spikes_cross_thresholds():
    baselines = [(1, "cpu_percent", 25.0), (1, "memory_percent", 45.0), (1, "bandwidth_mbps", 600.0),
                 (2, "latency_ms", 8.0), (2, "packet_loss_percent", 0.05)]
    calm = simulator.generate(baselines, random.Random(1), devices_per_tick=2, spike_chance=0)
    assert len(calm) == 5 and all(value < simulator.THRESHOLDS.get(metric, (float("inf"),))[0]
                                  for _, metric, value in calm)
    spikes = simulator.generate(baselines, random.Random(1), devices_per_tick=2, spike_chance=1)
    assert all(value >= simulator.THRESHOLDS[metric][0] for _, metric, value in spikes if metric in simulator.THRESHOLDS)


def test_simulated_readings_go_through_the_database_trigger(cursor):
    cursor.execute(db.APP_SQL["sim_baselines"])
    baselines = cursor.fetchall()
    cursor.execute("SELECT device_id FROM network_device WHERE status IN ('DOWN', 'MAINTENANCE')")
    silent = {row[0] for row in cursor.fetchall()}
    assert baselines and not silent & {device for device, _, _ in baselines}
    ids = [row[0] for row in execute_values(cursor, db.APP_SQL["sim_insert"],
                                            [(baselines[0][0], "cpu_percent", 99.0)], fetch=True)]
    cursor.execute(db.APP_SQL["sim_alerts_raised"], (ids,))
    assert [row[0] for row in cursor.fetchall()] == ["CRITICAL"]
