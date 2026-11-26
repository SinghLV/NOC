"""All application SQL lives here; inputs are passed as psycopg2 parameters."""
import os
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor

ROOT = Path(__file__).resolve().parents[1]


def connect():
    """Open the configured PostgreSQL connection."""
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and export it.")
    return psycopg2.connect(url)


def query(sql, params=()):
    """Run a read-only statement and return rows as a dataframe."""
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return pd.DataFrame()
        return pd.DataFrame(cur.fetchall())


def execute(sql, params=(), returning=False):
    """Run a write statement in its own transaction; rollback safely on FK/constraint errors."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone() if returning else cur.rowcount


def create_incident_for_alerts(description, priority, alert_ids, incident_id=None):
    """Create/attach incident and alerts atomically so an incident is never created empty."""
    if not alert_ids:
        raise ValueError("Select at least one alert.")
    with connect() as conn, conn.cursor() as cur:
        if incident_id is None:
            # Create the incident and attach selected alerts in the same transaction.
            cur.execute("INSERT INTO incident(description,priority,incident_status) VALUES (%s,%s,'OPEN') RETURNING incident_id", (description,priority))
            incident_id = cur.fetchone()[0]
        # Only attach alerts that are currently unassigned.
        cur.execute("UPDATE alert SET incident_id=%s WHERE alert_id = ANY(%s) AND incident_id IS NULL", (incident_id, alert_ids))
        if cur.rowcount != len(set(alert_ids)) and incident_id is not None:
            raise ValueError("One or more selected alerts were already assigned.")
        return incident_id


def report_queries():
    """Named reports, with their SQL also visible in the Reports screen."""
    return [
        ("Links with endpoint names", "Join links to devices twice to translate endpoint IDs.", "SELECT l.link_id, s.device_name AS source_device, t.device_name AS target_device, l.bandwidth, l.link_status FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id ORDER BY l.link_id", False),
        ("Devices ranked by alerts", "Ranks devices using the device alert count view.", "SELECT device_id, device_name, alert_count, RANK() OVER (ORDER BY alert_count DESC) AS alert_rank FROM v_device_alert_counts ORDER BY alert_rank, device_name", False),
        ("Open incidents by priority", "Groups active incidents and sums their attached alert counts.", "SELECT priority, COUNT(*) AS incident_count, SUM(alert_count) AS alert_count FROM v_open_incidents GROUP BY priority ORDER BY priority", False),
        ("Resolution time by priority", "Computes average and maximum resolved duration in minutes.", "SELECT priority, ROUND(AVG(EXTRACT(EPOCH FROM resolution_time)/60)::numeric,2) AS avg_minutes, ROUND(MAX(EXTRACT(EPOCH FROM resolution_time)/60)::numeric,2) AS max_minutes FROM v_incident_resolution_time GROUP BY priority ORDER BY priority", False),
        ("Interfaces without IPs", "Uses a left join to find interfaces with no address row.", "SELECT di.interface_id, d.device_name, di.interface_name FROM device_interface di JOIN network_device d USING(device_id) LEFT JOIN ip_address ip USING(interface_id) WHERE ip.ip_id IS NULL", False),
        ("VLAN usage", "Counts links per VLAN while retaining VLANs with no links.", "SELECT v.vlan_id, v.vlan_name, v.vlan_number, COUNT(lv.link_id) AS link_count FROM vlan v LEFT JOIN link_vlan lv USING(vlan_id) GROUP BY v.vlan_id ORDER BY v.vlan_number", False),
        ("Latest metric per device and type", "Uses ROW_NUMBER to select the latest reading in each group.", "SELECT device_id, device_name, metric_type, metric_value, recorded_at FROM (SELECT m.*, d.device_name, ROW_NUMBER() OVER(PARTITION BY m.device_id,m.metric_type ORDER BY m.recorded_at DESC,m.metric_id DESC) AS rn FROM monitoring_metric m JOIN network_device d USING(device_id)) ranked WHERE rn=1 ORDER BY device_name,metric_type", True),
        ("Unassigned alerts", "Lists alerts available for incident grouping.", "SELECT alert_id, severity, message, alert_status, created_at FROM alert WHERE incident_id IS NULL ORDER BY created_at DESC", False),
        ("Devices without recent metrics", "Uses NOT EXISTS to find devices without a reading in six hours.", "SELECT d.device_id, d.device_name FROM network_device d WHERE NOT EXISTS (SELECT 1 FROM monitoring_metric m WHERE m.device_id=d.device_id AND m.recorded_at >= now()-interval '6 hours') ORDER BY d.device_name", False),
        ("Trace incident to device", "Follows incident, alert, metric and device foreign keys.", "SELECT i.incident_id, i.description, a.alert_id, a.severity, m.metric_id, m.metric_type, m.metric_value, m.recorded_at, d.device_id, d.device_name FROM incident i JOIN alert a USING(incident_id) JOIN monitoring_metric m USING(metric_id) JOIN network_device d USING(device_id) WHERE i.incident_id=%s ORDER BY a.alert_id", False),
    ]



# Screen SQL statements are centralized here and referenced by source line key.
APP_SQL = {
    'line_105': 'INSERT INTO link_vlan(link_id,vlan_id) VALUES (%s,%s)',
    'line_108': 'SELECT lv.link_id,lv.vlan_id,v.vlan_name FROM link_vlan lv JOIN vlan v USING(vlan_id)',
    'line_111': 'DELETE FROM link_vlan WHERE link_id=%s AND vlan_id=%s',
    'line_112': 'SELECT l.link_id,s.device_name source,t.device_name target,l.bandwidth,l.link_status,COUNT(lv.vlan_id) vlan_count FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id LEFT JOIN link_vlan lv USING(link_id) GROUP BY l.link_id,s.device_name,t.device_name ORDER BY l.link_id',
    'line_128': 'INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,%s,%s)',
    'line_130': "SELECT d.device_name,m.metric_type,m.metric_value,m.recorded_at FROM monitoring_metric m JOIN network_device d USING(device_id) WHERE m.recorded_at>=now()-interval '48 hours' ORDER BY m.recorded_at",
    'line_146': "SELECT incident_id,description FROM incident WHERE incident_status IN ('OPEN','IN_PROGRESS') ORDER BY opened_at DESC",
    'line_154': "UPDATE alert SET alert_status='ACKNOWLEDGED' WHERE alert_id=%s AND alert_status='OPEN'",
    'line_158': 'SELECT incident_id,description,priority,incident_status,opened_at,resolved_at FROM incident ORDER BY opened_at DESC',
    'line_164': 'UPDATE incident SET incident_status=%s WHERE incident_id=%s',
    'line_173': 'SELECT incident_id FROM incident ORDER BY incident_id',
    'line_19': 'SELECT device_id,device_name,device_type,management_ip,status FROM network_device ORDER BY device_name',
    'line_29': "SELECT date_trunc('hour',created_at) hour,severity,COUNT(*) alerts FROM alert WHERE created_at>=now()-interval '48 hours' GROUP BY 1,2 ORDER BY 1",
    'line_32': 'SELECT device_name,alert_count FROM v_device_alert_counts ORDER BY alert_count DESC LIMIT 5',
    'line_34': "SELECT DISTINCT ON (d.device_id) d.device_name,m.metric_value,m.recorded_at FROM monitoring_metric m JOIN network_device d USING(device_id) WHERE m.metric_type='cpu_percent' ORDER BY d.device_id,m.recorded_at DESC",
    'line_44': 'INSERT INTO network_device(device_name,device_type,management_ip,status) VALUES (%s,%s,%s,%s)',
    'line_52': 'UPDATE network_device SET device_name=%s,device_type=%s,management_ip=%s,status=%s WHERE device_id=%s',
    'line_55': 'DELETE FROM network_device WHERE device_id=%s',
    'line_67': 'INSERT INTO device_interface(device_id,interface_name,mac_address,status) VALUES (%s,%s,%s,%s)',
    'line_69': 'SELECT di.interface_id,d.device_name,di.interface_name FROM device_interface di JOIN network_device d USING(device_id) ORDER BY d.device_name,di.interface_name',
    'line_79': 'INSERT INTO ip_address(interface_id,ip_address,subnet_mask) VALUES (%s,%s,%s)',
    'line_82': 'SELECT di.interface_id,d.device_name,di.interface_name,ip.ip_address,ip.subnet_mask FROM device_interface di JOIN network_device d USING(device_id) LEFT JOIN ip_address ip USING(interface_id) ORDER BY d.device_name,di.interface_name,ip.ip_address',
    'line_85': 'SELECT vlan_id,vlan_name,vlan_number FROM vlan ORDER BY vlan_number',
    'line_91': 'INSERT INTO network_link(source_device_id,target_device_id,bandwidth,link_status) VALUES (%s,%s,%s,%s)',
    'line_97': 'INSERT INTO vlan(vlan_name,vlan_number) VALUES (%s,%s)',
    'line_99': 'SELECT link_id,source_device_id,target_device_id,bandwidth,link_status FROM network_link ORDER BY link_id',
}

# Explicit screen query names make the database work easy to find during review.
APP_SQL.update({
    "device_status_counts": "SELECT status,COUNT(*) n FROM network_device GROUP BY status",
    "open_alert_severity_counts": "SELECT severity,COUNT(*) n FROM alert WHERE alert_status='OPEN' GROUP BY severity",
    "open_incident_count": "SELECT COUNT(*) n FROM incident WHERE incident_status IN ('OPEN','IN_PROGRESS')",
    "avg_resolution_minutes": "SELECT AVG(EXTRACT(EPOCH FROM resolution_time)/60) minutes FROM v_incident_resolution_time",
    "device_interfaces_ips": "SELECT di.interface_name,di.mac_address,di.status,ip.ip_address,ip.subnet_mask FROM device_interface di LEFT JOIN ip_address ip USING(interface_id) WHERE di.device_id=%s",
    "device_links": "SELECT l.link_id,s.device_name source,t.device_name target,l.bandwidth,l.link_status FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id WHERE l.source_device_id=%s OR l.target_device_id=%s",
    "device_recent_metrics": "SELECT metric_type,metric_value,recorded_at FROM monitoring_metric WHERE device_id=%s ORDER BY recorded_at DESC LIMIT 50",
    "device_alerts": "SELECT a.alert_id,a.severity,a.message,a.alert_status,a.created_at FROM alert a JOIN monitoring_metric m USING(metric_id) WHERE m.device_id=%s ORDER BY a.created_at DESC LIMIT 50",
    "incident_resolution": "SELECT incident_id,priority,opened_at,resolved_at,resolution_time FROM v_incident_resolution_time WHERE incident_id=%s",
    "incident_alert_details": "SELECT a.alert_id,a.severity,a.message,a.alert_status,m.metric_type,m.metric_value,d.device_name FROM alert a JOIN monitoring_metric m USING(metric_id) JOIN network_device d USING(device_id) WHERE a.incident_id=%s",
    "alert_filter": "SELECT a.alert_id,a.severity,a.message,a.alert_status,a.created_at,d.device_name,a.incident_id FROM alert a JOIN monitoring_metric m USING(metric_id) JOIN network_device d USING(device_id) WHERE a.severity=ANY(%s) AND a.alert_status=ANY(%s)",
    "alert_device_filter": " AND d.device_name=%s",
    "alert_order": " ORDER BY a.created_at DESC",
    "explain_prefix": "EXPLAIN ANALYZE ",
    "demo_missing_device_interface": "INSERT INTO device_interface(device_id,interface_name) VALUES (2147483000,'Gi9/9')",
    "demo_duplicate_mac": "INSERT INTO device_interface(device_id,interface_name,mac_address) SELECT device_id,'demo',mac_address FROM device_interface WHERE mac_address IS NOT NULL LIMIT 1",
    "demo_duplicate_vlan": "INSERT INTO vlan(vlan_name,vlan_number) SELECT 'duplicate',vlan_number FROM vlan LIMIT 1",
    "demo_same_link_endpoint": "INSERT INTO network_link(source_device_id,target_device_id) SELECT device_id,device_id FROM network_device LIMIT 1",
    "demo_duplicate_link_vlan": "INSERT INTO link_vlan(link_id,vlan_id) SELECT link_id,vlan_id FROM link_vlan LIMIT 1",
    "demo_metric_missing_device": "INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (2147483000,'cpu_percent',99)",
    "demo_invalid_severity": "INSERT INTO alert(metric_id,severity) SELECT metric_id,'INVALID' FROM monitoring_metric LIMIT 1",
    "demo_delete_referenced_device": "DELETE FROM network_device WHERE device_id=(SELECT device_id FROM device_interface LIMIT 1)",
})


def alerts_for_filter(severities, statuses, device_name="All"):
    """Filter alerts by severity, status and optional device with bound values."""
    sql = APP_SQL["alert_filter"]
    params = [severities, statuses]
    if device_name != "All":
        sql += APP_SQL["alert_device_filter"]
        params.append(device_name)
    return query(sql + APP_SQL["alert_order"], tuple(params))


def explain_analyze(sql, params=()):
    """Return the execution plan for a parameterized report query."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(APP_SQL["explain_prefix"] + sql, params)
        return "\n".join(row[0] for row in cur.fetchall())
