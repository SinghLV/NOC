"""All application SQL lives here; inputs are passed as psycopg2 parameters."""
import os
import re
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2 import sql as pgsql
from psycopg2.extras import execute_values

from modules import sql_guard

def _session_role():
    """The signed-in user's role in a running app, or None (tests, the seed script, before sign-in)."""
    try:
        from streamlit import runtime
        if not runtime.exists():
            return None
        import streamlit as st
        user = st.session_state.get("user")
        return user.get("role") if user else None
    except Exception:
        return None


def connect(privileged=False):
    """Open a PostgreSQL connection for the signed-in user.

    A manager supervises read-only, so a manager's connection logs in as noc_readonly (when READONLY_DATABASE_URL is
    set) and is a read-only transaction either way: PostgreSQL itself refuses any write. privileged=True is only for
    sign-in bookkeeping, which runs before anyone is signed in.
    """
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and export it.")
    manager = not privileged and _session_role() == "MANAGER"
    conn = psycopg2.connect(os.getenv("READONLY_DATABASE_URL") or url if manager else url)
    if manager:
        conn.set_session(readonly=True)
    return conn


@contextmanager
def connection(privileged=False):
    """Open one transaction and always close the underlying PostgreSQL connection."""
    conn = connect(privileged)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def frame(cur, max_rows=None):
    """Turn the cursor's result into a dataframe that keeps its column names even when no rows came back."""
    if cur.description is None:
        return pd.DataFrame()
    rows = cur.fetchall() if max_rows is None else cur.fetchmany(max_rows)
    return pd.DataFrame(rows, columns=[col.name for col in cur.description])


def query(sql, params=()):
    """Run a read-only statement and return rows as a dataframe."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return frame(cur)


def execute(sql, params=(), returning=False):
    """Run a write statement in its own transaction; rollback safely on FK/constraint errors."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone() if returning else cur.rowcount


def save_device(device, profile, device_id=None):
    """Add a device (device_id None) or change one, together with its vendor, model and site, in one transaction."""
    with connection() as conn, conn.cursor() as cur:
        if device_id is None:
            cur.execute(APP_SQL["device_create"], device)
            device_id = cur.fetchone()[0]
        else:
            cur.execute(APP_SQL["device_update"], (*device, device_id))
        cur.execute(APP_SQL["device_profile_upsert"], (device_id, *profile))
        return device_id


def create_incident_for_alerts(description, priority, alert_ids, incident_id=None, owner_id=None):
    """Create/attach incident and alerts atomically so an incident is never created empty.

    owner_id, when given, records who is handling a new incident, in the same transaction.
    """
    if not alert_ids:
        raise ValueError("Select at least one alert.")
    with connection() as conn, conn.cursor() as cur:
        if incident_id is None:
            # Create the incident and attach selected alerts in the same transaction.
            cur.execute("INSERT INTO incident(description,priority,incident_status) VALUES (%s,%s,'OPEN') RETURNING incident_id", (description,priority))
            incident_id = cur.fetchone()[0]
            if owner_id is not None:
                # The operator who opens the incident is the one handling it.
                cur.execute(APP_SQL["incident_take_ownership"], (incident_id, owner_id))
        # Only attach alerts that are currently unassigned; any mismatch rolls the whole transaction back.
        cur.execute("UPDATE alert SET incident_id=%s WHERE alert_id = ANY(%s) AND incident_id IS NULL", (incident_id, alert_ids))
        if cur.rowcount != len(set(alert_ids)):
            raise ValueError("One or more selected alerts were already assigned.")
        return incident_id


# ---------- Sign-in bookkeeping (privileged connection: it runs before anyone is signed in) ----------
AUTH_SQL = {
    # The account behind a username, with how many minutes of lockout remain (0 when not locked).
    "user_for_login": """SELECT user_id, username, full_name, role, password_hash, failed_attempts, is_active,
       GREATEST(0, CEIL(EXTRACT(EPOCH FROM locked_until - now()) / 60))::int AS locked_minutes_left
FROM app_user WHERE username = %s""",
    # Record one sign-in attempt.
    "record_login": "INSERT INTO login_event (username, success, reason) VALUES (%s, %s, %s)",
    # A wrong password: count it, and lock the account once the limit is reached; returns whether it is now locked.
    "record_failure": """UPDATE app_user
SET failed_attempts = CASE WHEN failed_attempts + 1 >= %s THEN 0 ELSE failed_attempts + 1 END,
    locked_until = CASE WHEN failed_attempts + 1 >= %s THEN now() + make_interval(mins => %s) ELSE locked_until END
WHERE user_id = %s
RETURNING locked_until IS NOT NULL AND locked_until > now()""",
    # A successful sign-in clears the failure count and any lock.
    "record_success": "UPDATE app_user SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s",
    # Password hash of one user, to check the current password before changing it.
    "password_hash_of": "SELECT password_hash FROM app_user WHERE user_id = %s",
    # Store a new password hash.
    "set_password_hash": "UPDATE app_user SET password_hash = %s WHERE user_id = %s",
}


def user_for_login(username):
    """The account for a sign-in attempt as a dict, or None."""
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["user_for_login"], (username,))
        row = cur.fetchone()
        return dict(zip([c.name for c in cur.description], row)) if row else None


def record_login(username, success, reason=None):
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["record_login"], (username, success, reason))


def record_failed_login(user_id, username, max_failed, lock_minutes):
    """Count a wrong password and log it in one transaction; returns True when the account is now locked."""
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["record_failure"], (max_failed, max_failed, lock_minutes, user_id))
        locked = cur.fetchone()[0]
        cur.execute(AUTH_SQL["record_login"], (username, False, "locked now" if locked else "wrong password"))
        return locked


def record_successful_login(user_id, username):
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["record_success"], (user_id,))
        cur.execute(AUTH_SQL["record_login"], (username, True, None))


def password_hash_of(user_id):
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["password_hash_of"], (user_id,))
        row = cur.fetchone()
        return row[0] if row else ""


def set_password_hash(user_id, password_hash):
    with connection(privileged=True) as conn, conn.cursor() as cur:
        cur.execute(AUTH_SQL["set_password_hash"], (password_hash, user_id))


QUERIES_FILE = Path(__file__).resolve().parents[1] / "db" / "queries.sql"
QUERY_HEADER = re.compile(r"^-- Query (\w+): (.+)$", re.MULTILINE)
REPORT_IDS = [str(n) for n in range(1, 11)]  # the ten required named reports
EXPLAIN_REPORT_ID = "7"   # latest reading per device and type: shown with EXPLAIN ANALYZE
INDEX_DEMO_ID = "7b"      # single-device lookup whose plan uses idx_metric_device_time
NamedQuery = namedtuple("NamedQuery", "query_id title explanation display_sql sql")


def named_queries():
    """Parse db/queries.sql so the app runs and shows exactly the SQL the examiners read."""
    parts = QUERY_HEADER.split(QUERIES_FILE.read_text(encoding="utf-8"))
    queries = {}
    for query_id, title, body in zip(parts[1::3], parts[2::3], parts[3::3]):
        lines = body.strip().splitlines()
        explanation = next((line.split(":", 1)[1].strip() for line in lines if line.startswith("-- Explanation:")), "")
        display_sql = "\n".join(line for line in lines if not line.startswith("-- Explanation:"))
        # Comments are dropped before execution so placeholders inside them are not bound.
        sql = "\n".join(line for line in lines if not line.lstrip().startswith("--")).strip().rstrip(";")
        queries[query_id] = NamedQuery(query_id, title.strip(), explanation, display_sql, sql)
    return queries


def report_queries():
    """The ten required named reports, in file order."""
    queries = named_queries()
    return [queries[query_id] for query_id in REPORT_IDS]



# Screen SQL statements are centralized here. Comments describe each statement's purpose.
APP_SQL = {
    "devices_list": "SELECT d.device_id,d.device_name,d.device_type,p.vendor,p.model,p.site,d.management_ip,d.status FROM network_device d LEFT JOIN device_profile p USING (device_id) ORDER BY d.device_name",  # Devices with their vendor, model and site for search and selectors.
    "device_profile_upsert": "INSERT INTO device_profile (device_id, vendor, model, site) VALUES (%s, %s, %s, %s) ON CONFLICT (device_id) DO UPDATE SET vendor = EXCLUDED.vendor, model = EXCLUDED.model, site = EXCLUDED.site",  # Store or change a device's vendor, model and site.
    "shell_status": "SELECT current_database() AS database",  # Checks the connection and names the database in the page path.
    # Dashboard in one row: devices, alerts, incidents, resolution time and SLA.
    "dashboard_summary": """SELECT
       (SELECT COUNT(*) FROM network_device) AS devices,
       (SELECT COUNT(*) FROM network_device WHERE status = 'UP') AS devices_up,
       (SELECT COUNT(*) FROM network_device WHERE status = 'DEGRADED') AS devices_degraded,
       (SELECT COUNT(*) FROM network_device WHERE status = 'MAINTENANCE') AS devices_maintenance,
       (SELECT COUNT(*) FROM network_device WHERE status = 'DOWN') AS devices_down,
       (SELECT COUNT(*) FROM alert) AS alerts,
       (SELECT COUNT(*) FROM alert WHERE alert_status = 'OPEN' AND severity = 'CRITICAL') AS open_critical,
       (SELECT COUNT(*) FROM alert WHERE alert_status = 'OPEN' AND severity = 'WARNING') AS open_warning,
       (SELECT COUNT(*) FROM alert WHERE alert_status = 'OPEN' AND severity = 'INFO') AS open_info,
       (SELECT COUNT(*) FROM alert WHERE alert_status = 'ACKNOWLEDGED') AS acknowledged,
       (SELECT COUNT(*) FROM alert WHERE incident_id IS NOT NULL) AS grouped_alerts,
       (SELECT COUNT(*) FROM incident) AS incidents,
       (SELECT COUNT(*) FROM v_open_incidents) AS open_incidents,
       (SELECT COUNT(*) FROM v_incident_resolution_time) AS resolved_incidents,
       (SELECT AVG(EXTRACT(EPOCH FROM resolution_time) / 60) FROM v_incident_resolution_time) AS avg_resolution_minutes,
       (SELECT COUNT(*) FROM v_sla_breaches) AS sla_breaches,
       (SELECT COUNT(*) FILTER (WHERE severity = 'CRITICAL') FROM v_sla_breaches) AS critical_breaches,
       EXTRACT(EPOCH FROM now() - (SELECT MAX(recorded_at) FROM monitoring_metric)) / 3600 AS hours_since_reading""",
    "dashboard_incident_status_counts": "SELECT incident_status, COUNT(*) AS n FROM incident GROUP BY incident_status",  # Incidents per lifecycle state for the status chips.
    "dashboard_oldest_critical": "SELECT a.created_at, d.device_name, m.metric_type, m.metric_value FROM alert a JOIN monitoring_metric m USING (metric_id) JOIN network_device d USING (device_id) WHERE a.alert_status = 'OPEN' AND a.severity = 'CRITICAL' ORDER BY a.created_at LIMIT 1",  # The longest-waiting open critical alert, for the dashboard banner.
    # Live simulator: each reporting device's typical (median) value per metric; DOWN and MAINTENANCE devices send nothing.
    "sim_baselines": """SELECT m.device_id, m.metric_type,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY m.metric_value)::float AS typical
FROM monitoring_metric m JOIN network_device d USING (device_id)
WHERE d.status NOT IN ('DOWN', 'MAINTENANCE')
GROUP BY m.device_id, m.metric_type""",
    "sim_insert": "INSERT INTO monitoring_metric (device_id, metric_type, metric_value) VALUES %s RETURNING metric_id",  # Store one tick of simulated readings; the trigger raises any alerts.
    "sim_alerts_raised": "SELECT a.severity, d.device_name, m.metric_type, m.metric_value FROM alert a JOIN monitoring_metric m USING (metric_id) JOIN network_device d USING (device_id) WHERE a.metric_id = ANY(%s) ORDER BY a.alert_id",  # The alerts the trigger raised for those readings, for the live pop-ups.
    "sla_breaches": "SELECT alert_id, severity, device_name, metric_type, metric_value, created_at, sla_minutes, minutes_open FROM v_sla_breaches ORDER BY minutes_open - sla_minutes DESC",  # Open alerts past their response-time target.
    "dashboard_alert_feed": "SELECT a.severity, a.alert_status, a.created_at, d.device_name, m.metric_type, m.metric_value FROM alert a JOIN monitoring_metric m USING (metric_id) JOIN network_device d USING (device_id) ORDER BY a.created_at DESC, a.alert_id DESC LIMIT 7",  # The newest alerts with their device and reading, for the live feed.
    "dashboard_open_incident_list": "SELECT incident_id, priority, incident_status, description, alert_count, opened_at FROM v_open_incidents ORDER BY opened_at",  # Open and in-progress incidents with their alert counts.
    "dashboard_alerts_by_hour": "SELECT date_trunc('hour',created_at) AS hour,severity,COUNT(*) AS alerts FROM alert WHERE created_at>=now()-interval '48 hours' GROUP BY 1,2 ORDER BY 1",  # Aggregate alert volume for the 48-hour chart.
    "dashboard_top_alert_devices": "SELECT device_name,alert_count FROM v_device_alert_counts ORDER BY alert_count DESC LIMIT 5",  # Select five devices with the most alerts.
    "dashboard_latest_cpu": "SELECT DISTINCT ON (d.device_id) d.device_name,m.metric_value,m.recorded_at FROM monitoring_metric m JOIN network_device d USING(device_id) WHERE m.metric_type='cpu_percent' ORDER BY d.device_id,m.recorded_at DESC",  # Show each device's most recent CPU reading.
    "device_create": "INSERT INTO network_device(device_name,device_type,management_ip,status) VALUES (%s,%s,%s,%s) RETURNING device_id",  # Add a device with bound form values.
    "device_update": "UPDATE network_device SET device_name=%s,device_type=%s,management_ip=%s,status=%s WHERE device_id=%s",  # Edit a selected device.
    "device_delete": "DELETE FROM network_device WHERE device_id=%s",  # Let foreign keys protect referenced devices.
    "device_interfaces_ips": "SELECT di.interface_name,di.mac_address,di.status,ip.ip_address,ip.subnet_mask FROM device_interface di LEFT JOIN ip_address ip USING(interface_id) WHERE di.device_id=%s",  # Show a device's interfaces and addresses.
    "device_links": "SELECT l.link_id,CASE WHEN l.source_device_id=%s THEN 'source' ELSE 'target' END AS device_role,s.device_name AS source,t.device_name AS target,l.bandwidth,l.link_status FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id WHERE l.source_device_id=%s OR l.target_device_id=%s ORDER BY device_role,l.link_id",  # Show links where the device is the source or the target, labelled by role.
    "device_recent_metrics": "SELECT metric_type,metric_value,recorded_at FROM monitoring_metric WHERE device_id=%s ORDER BY recorded_at DESC LIMIT 50",  # Show recent readings for a device.
    "device_alerts": "SELECT a.alert_id,a.severity,a.message,a.alert_status,a.created_at FROM alert a JOIN monitoring_metric m USING(metric_id) WHERE m.device_id=%s ORDER BY a.created_at DESC LIMIT 50",  # Show alerts generated by a device's readings.
    "interface_create": "INSERT INTO device_interface(device_id,interface_name,mac_address,status) VALUES (%s,%s,%s,%s)",  # Add an interface under a device.
    "interfaces_list": "SELECT di.interface_id,d.device_name,di.interface_name FROM device_interface di JOIN network_device d USING(device_id) ORDER BY d.device_name,di.interface_name",  # Provide interface choices and names.
    "ip_create": "INSERT INTO ip_address(interface_id,ip_address,subnet_mask) VALUES (%s,%s,%s)",  # Add one address per row.
    "interfaces_with_ips": "SELECT di.interface_id,d.device_name,di.interface_name,ip.ip_address,ip.subnet_mask FROM device_interface di JOIN network_device d USING(device_id) LEFT JOIN ip_address ip USING(interface_id) ORDER BY d.device_name,di.interface_name,ip.ip_address",  # Display interfaces and their separate IP rows.
    "vlans_list": "SELECT vlan_id,vlan_name,vlan_number FROM vlan ORDER BY vlan_number",  # Provide VLAN selector choices.
    "link_create": "INSERT INTO network_link(source_device_id,target_device_id,bandwidth,link_status) VALUES (%s,%s,%s,%s)",  # Create a directed source-to-target network link.
    "vlan_create": "INSERT INTO vlan(vlan_name,vlan_number) VALUES (%s,%s)",  # Add a VLAN protected by its unique number constraint.
    "links_list": "SELECT link_id,source_device_id,target_device_id,bandwidth,link_status FROM network_link ORDER BY link_id",  # Load topology edges and link selectors.
    "link_vlan_create": "INSERT INTO link_vlan(link_id,vlan_id) VALUES (%s,%s)",  # Assign a VLAN to a link through the junction relation.
    "link_vlan_list": "SELECT lv.link_id,lv.vlan_id,v.vlan_name FROM link_vlan lv JOIN vlan v USING(vlan_id)",  # Show link-to-VLAN junction rows.
    "link_vlan_delete": "DELETE FROM link_vlan WHERE link_id=%s AND vlan_id=%s",  # Remove one link-to-VLAN assignment.
    "links_with_vlan_counts": "SELECT l.link_id,s.device_name source,t.device_name target,l.bandwidth,l.link_status,COUNT(lv.vlan_id) vlan_count FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id LEFT JOIN link_vlan lv USING(link_id) GROUP BY l.link_id,s.device_name,t.device_name ORDER BY l.link_id",  # List links with their attached VLAN totals.
    "metric_create": "INSERT INTO monitoring_metric(device_id,metric_type,metric_value) VALUES (%s,%s,%s)",  # Insert a reading and let the trigger raise any alert.
    "metrics_last_48h": "SELECT d.device_name,m.metric_type,m.metric_value,m.recorded_at FROM monitoring_metric m JOIN network_device d USING(device_id) WHERE m.recorded_at>=now()-interval '48 hours' ORDER BY m.recorded_at",  # Load recent metric points for charts.
    "alerts_in_period": "SELECT a.alert_id, a.created_at, a.severity, a.alert_status, d.device_name, p.model, m.metric_type, m.metric_value, a.incident_id, a.message FROM alert a JOIN monitoring_metric m USING (metric_id) JOIN network_device d USING (device_id) LEFT JOIN device_profile p USING (device_id) WHERE a.created_at >= now() - make_interval(days => %s) ORDER BY a.created_at DESC",  # Alerts raised in the last N days with device, model and reading, newest first.
    "alerts_acknowledge": "UPDATE alert SET alert_status = 'ACKNOWLEDGED' WHERE alert_id = ANY(%s) AND alert_status = 'OPEN'",  # Acknowledge the chosen alerts that are still open (stops their SLA clock).
    "active_incidents": "SELECT incident_id,description FROM incident WHERE incident_status IN ('OPEN','IN_PROGRESS') ORDER BY opened_at DESC",  # List incidents that may accept alert attachments.
    "incidents_list": "SELECT i.incident_id,i.description,i.priority,i.incident_status,u.full_name AS handled_by,i.opened_at,i.resolved_at FROM incident i LEFT JOIN incident_owner o USING (incident_id) LEFT JOIN app_user u ON u.user_id = o.user_id WHERE i.incident_status = ANY(%s) ORDER BY i.opened_at DESC LIMIT 500",  # Incidents in the chosen states, newest first, with who is handling each.
    "incident_resolution": "SELECT incident_id,priority,opened_at,resolved_at,resolution_time FROM v_incident_resolution_time WHERE incident_id=%s",  # Read the derived resolution time for one incident.
    "incident_alert_details": "SELECT a.alert_id,a.severity,a.message,a.alert_status,m.metric_type,m.metric_value,d.device_name FROM alert a JOIN monitoring_metric m USING(metric_id) JOIN network_device d USING(device_id) WHERE a.incident_id=%s",  # Trace attached alerts to readings and devices.
    "incident_status_update": "UPDATE incident SET incident_status=%s WHERE incident_id=%s",  # Change state and invoke the resolution trigger when applicable.
    "incident_take_ownership": "INSERT INTO incident_owner (incident_id, user_id) VALUES (%s, %s) ON CONFLICT (incident_id) DO UPDATE SET user_id = EXCLUDED.user_id, assigned_at = now()",  # Record (or change) who is handling an incident.
    "incident_ids": "SELECT incident_id FROM incident ORDER BY incident_id",  # Provide choices to the incident trace report.
    "explain_prefix": "EXPLAIN ANALYZE ",  # Prefix the named latest-metric query with its query plan command.
}

def insert_readings(readings):
    """Insert simulated (device_id, metric_type, value) readings in one transaction; returns the alerts they raised."""
    with connection() as conn, conn.cursor() as cur:
        ids = [row[0] for row in execute_values(cur, APP_SQL["sim_insert"], readings, fetch=True)]
        cur.execute(APP_SQL["sim_alerts_raised"], (ids,))
        return cur.fetchall()


def explain_analyze(sql, params=()):
    """Return the execution plan for a parameterized report query."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute(APP_SQL["explain_prefix"] + sql, params)
        return "\n".join(row[0] for row in cur.fetchall())


# =====================================================================================
# Add-on features (Prompt 2). These read the 9 core tables and write only to the
# extension tables in db/extensions.sql (anomaly_score, saved_query); audit_log is
# written by triggers. Sandbox and ledger demos always roll back.
# =====================================================================================

ADDON_SQL = {
    # Row counts of the core and extension tables, used to prove that the sandbox rolled back.
    "table_counts": """
        SELECT 'network_device' AS table_name, COUNT(*) AS row_count FROM network_device
        UNION ALL SELECT 'device_interface', COUNT(*) FROM device_interface
        UNION ALL SELECT 'ip_address', COUNT(*) FROM ip_address
        UNION ALL SELECT 'network_link', COUNT(*) FROM network_link
        UNION ALL SELECT 'vlan', COUNT(*) FROM vlan
        UNION ALL SELECT 'link_vlan', COUNT(*) FROM link_vlan
        UNION ALL SELECT 'monitoring_metric', COUNT(*) FROM monitoring_metric
        UNION ALL SELECT 'incident', COUNT(*) FROM incident
        UNION ALL SELECT 'alert', COUNT(*) FROM alert
        UNION ALL SELECT 'audit_log', COUNT(*) FROM audit_log""",
    # Cap the run time of console, builder and sandbox statements (local to the transaction).
    "statement_timeout": "SELECT set_config('statement_timeout', %s, true)",
    # Column names and types of one allowlisted table or view, for the query builder.
    "builder_columns": """
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position""",
    # Saved console queries, newest first.
    "saved_query_list": "SELECT query_id, query_name, query_text, created_at FROM saved_query ORDER BY created_at DESC",
    # Save a console query, replacing the text if the name already exists.
    "saved_query_upsert": """
        INSERT INTO saved_query (query_name, query_text) VALUES (%s, %s)
        ON CONFLICT (query_name) DO UPDATE SET query_text = EXCLUDED.query_text, created_at = now()""",
    # Remove one saved query.
    "saved_query_delete": "DELETE FROM saved_query WHERE query_id = %s",
    # Recent readings with their device and whether the trigger raised an alert for each (the static-rule baseline).
    "ml_readings": """
        SELECT m.metric_id, m.device_id, d.device_name, m.metric_type,
               m.metric_value::float AS metric_value, m.recorded_at,
               EXISTS (SELECT 1 FROM alert a WHERE a.metric_id = m.metric_id) AS has_alert
        FROM monitoring_metric m
        JOIN network_device d USING (device_id)
        -- the latest 48-hour monitoring window (the year of history is for period analysis, not for these models)
        WHERE m.recorded_at >= (SELECT MAX(recorded_at) FROM monitoring_metric) - INTERVAL '48 hours'
        ORDER BY m.device_id, m.metric_type, m.recorded_at""",
    # Store one model's score per reading; re-running a model replaces its previous scores.
    "ml_score_upsert": """
        INSERT INTO anomaly_score (metric_id, model_name, score, is_anomaly) VALUES %s
        ON CONFLICT (metric_id, model_name)
        DO UPDATE SET score = EXCLUDED.score, is_anomaly = EXCLUDED.is_anomaly, scored_at = now()""",
    # Number of saved scores and flagged readings per model.
    "ml_saved_summary": """
        SELECT model_name, COUNT(*) AS scored, COUNT(*) FILTER (WHERE is_anomaly) AS flagged, MAX(scored_at) AS scored_at
        FROM anomaly_score GROUP BY model_name ORDER BY model_name""",
    # The full ledger in chain order.
    "ledger_rows": """
        SELECT audit_id, entity_type, entity_id, action, old_value, new_value, logged_at, prev_hash, record_hash
        FROM audit_log ORDER BY audit_id""",
    # Recompute every hash and link inside PostgreSQL.
    "ledger_verify": "SELECT is_valid, first_broken_id, rows_checked FROM fn_verify_audit_chain()",
    # The newest block's hash: the value to write down as an external anchor.
    "ledger_head": "SELECT audit_id, record_hash FROM audit_log ORDER BY audit_id DESC LIMIT 1",
    # Direct changes that the append-only triggers must refuse.
    "ledger_try_update": "UPDATE audit_log SET new_value = 'EDITED' WHERE audit_id = (SELECT MIN(audit_id) FROM audit_log)",
    "ledger_try_delete": "DELETE FROM audit_log WHERE audit_id = (SELECT MAX(audit_id) FROM audit_log)",
    "ledger_try_truncate": "TRUNCATE audit_log",
    # Tamper demo only: switch off the append-only guard inside a transaction that is rolled back.
    "ledger_disable_guard": "ALTER TABLE audit_log DISABLE TRIGGER trg_audit_no_change",
    # Tamper demo: change one stored value.
    "ledger_tamper_edit": "UPDATE audit_log SET new_value = 'TAMPERED' WHERE audit_id = %s",
    # Tamper demo: remove one block from the chain.
    "ledger_tamper_delete": "DELETE FROM audit_log WHERE audit_id = %s",
    # Forge demo: the blocks from the tampered one onwards, which an attacker would have to rehash.
    "ledger_rows_from": "SELECT audit_id, prev_hash FROM audit_log WHERE audit_id >= %s ORDER BY audit_id",
    # Forge demo: rewrite one block's links with fn_audit_hash so the chain looks valid again.
    "ledger_rehash": """
        UPDATE audit_log
        SET prev_hash = %s,
            record_hash = fn_audit_hash(%s, entity_type, entity_id, action, old_value, new_value, logged_at)
        WHERE audit_id = %s
        RETURNING record_hash""",
    # Devices with their alert totals, for the 3D topology nodes.
    "topology_nodes": """
        SELECT d.device_id, d.device_name, d.device_type, d.status, d.management_ip,
               COALESCE(c.alert_count, 0) AS alert_count
        FROM network_device d
        LEFT JOIN v_device_alert_counts c USING (device_id)
        ORDER BY d.device_id""",
    # Links with the VLAN numbers they carry, for the 3D topology edges.
    "topology_links": """
        SELECT l.link_id, l.source_device_id, l.target_device_id, l.bandwidth, l.link_status,
               COALESCE(string_agg(v.vlan_number::text, ', ' ORDER BY v.vlan_number), '-') AS vlans
        FROM network_link l
        LEFT JOIN link_vlan lv USING (link_id)
        LEFT JOIN vlan v USING (vlan_id)
        GROUP BY l.link_id
        ORDER BY l.link_id""",
}


# ---------- Analytics Studio: preset datasets and the chart each one starts with ----------
ChartPreset = namedtuple("ChartPreset", "name description sql chart x y color")

ANALYTICS_PRESETS = [
    ChartPreset(
        "Alerts by severity", "Share of all alerts at each severity.",
        # Count alerts per severity.
        "SELECT severity, COUNT(*) AS alerts FROM alert GROUP BY severity ORDER BY alerts DESC",
        "Donut", "severity", "alerts", None),
    ChartPreset(
        "Peak reading vs warning threshold", "Each device's highest reading as a % of the trigger's warning level; above 100 means it alerted.",
        # Join readings to an inline VALUES table holding the same warning thresholds as trg_metric_raises_alert.
        """SELECT d.device_name, m.metric_type,
       ROUND(MAX(m.metric_value) / t.warning * 100, 1) AS pct_of_warning
FROM monitoring_metric m
JOIN network_device d USING (device_id)
JOIN (VALUES ('cpu_percent', 80), ('memory_percent', 85),
             ('latency_ms', 100), ('packet_loss_percent', 2)) AS t(metric_type, warning)
  ON t.metric_type = m.metric_type
GROUP BY d.device_name, m.metric_type, t.warning
ORDER BY d.device_name, m.metric_type""",
        "Heatmap", "metric_type", "pct_of_warning", "device_name"),
    ChartPreset(
        "Devices by type and status", "Inventory split by device type, then operational status.",
        # Count devices per type and status.
        "SELECT device_type, status, COUNT(*) AS devices FROM network_device GROUP BY device_type, status ORDER BY device_type, status",
        "Treemap", "device_type", "devices", "status"),
    ChartPreset(
        "Alerts per hour", "Alert volume per hour, split by severity.",
        # Bucket alerts into hours with date_trunc.
        "SELECT date_trunc('hour', created_at) AS hour, severity, COUNT(*) AS alerts FROM alert GROUP BY 1, 2 ORDER BY 1",
        "Area", "hour", "alerts", "severity"),
    ChartPreset(
        "Incidents by priority and status", "Incidents grouped by priority, then lifecycle status.",
        # Count incidents per priority and status.
        "SELECT priority, incident_status, COUNT(*) AS incidents FROM incident GROUP BY priority, incident_status ORDER BY priority",
        "Sunburst", "priority", "incidents", "incident_status"),
    ChartPreset(
        "Alerts by device and severity", "Which devices raise the most alerts, and how serious they are.",
        # Follow alert -> metric -> device and count per device and severity.
        """SELECT d.device_name, a.severity, COUNT(*) AS alerts
FROM alert a
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
GROUP BY d.device_name, a.severity
ORDER BY d.device_name""",
        "Stacked bar", "device_name", "alerts", "severity"),
    ChartPreset(
        "CPU readings over time", "Every CPU reading per device across the sample window.",
        # Raw CPU readings with their device.
        """SELECT m.recorded_at, d.device_name, m.metric_value::float AS cpu_percent
FROM monitoring_metric m JOIN network_device d USING (device_id)
WHERE m.metric_type = 'cpu_percent'
ORDER BY m.recorded_at""",
        "Line", "recorded_at", "cpu_percent", "device_name"),
    ChartPreset(
        "Link capacity by status", "Total link bandwidth (Mbps) that is UP, DEGRADED or DOWN.",
        # Sum link bandwidth per status.
        "SELECT link_status, SUM(bandwidth) AS total_mbps FROM network_link GROUP BY link_status ORDER BY total_mbps DESC",
        "Pie", "link_status", "total_mbps", None),
    ChartPreset(
        "VLAN usage", "How many links carry each VLAN (0 for unused ones).",
        # LEFT JOIN keeps VLANs that no link carries.
        """SELECT v.vlan_name, COUNT(lv.link_id) AS links
FROM vlan v LEFT JOIN link_vlan lv USING (vlan_id)
GROUP BY v.vlan_name ORDER BY links DESC""",
        "Funnel", "vlan_name", "links", None),
    ChartPreset(
        "Metric value distribution", "Spread of readings per metric type (bandwidth excluded for scale).",
        # Raw readings of the alerting metric types.
        """SELECT metric_type, metric_value::float AS metric_value
FROM monitoring_metric WHERE metric_type <> 'bandwidth_mbps'""",
        "Box", "metric_type", "metric_value", None),
]


# ---------- Read-only access for the SQL console and query builder ----------
@contextmanager
def readonly_cursor(timeout_ms=5000):
    """Cursor in a READ ONLY transaction with a statement timeout that is always rolled back.

    When READONLY_DATABASE_URL is set it logs in as noc_readonly (SELECT-only grants, read-only by default),
    so a write is refused by role privileges as well as by the transaction mode.
    """
    url = os.getenv("READONLY_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and export it.")
    conn = psycopg2.connect(url)
    conn.set_session(readonly=True)
    try:
        with conn.cursor() as cur:
            cur.execute(ADDON_SQL["statement_timeout"], (str(timeout_ms),))
            yield cur
    finally:
        conn.rollback()
        conn.close()


def run_console(text, max_rows=1000):
    """Run one read-only statement typed by the user; returns (dataframe, truncated)."""
    statement = sql_guard.readonly_statement(text)
    with readonly_cursor() as cur:
        cur.execute(statement)  # no parameters, so % signs in the user's SQL are left alone
        df = frame(cur, max_rows + 1)
    return df.head(max_rows), len(df) > max_rows


def explain_console(text):
    """EXPLAIN (without ANALYZE) a read-only statement typed by the user."""
    statement = sql_guard.readonly_statement(text)
    with readonly_cursor() as cur:
        cur.execute("EXPLAIN " + statement)
        return "\n".join(row[0] for row in cur.fetchall())


# ---------- Query builder: dynamic SQL composed from allowlisted names ----------
BUILDER_SOURCES = [
    "network_device", "device_interface", "ip_address", "network_link", "vlan", "link_vlan",
    "monitoring_metric", "alert", "incident",
    "v_open_incidents", "v_device_alert_counts", "v_incident_resolution_time",
    "anomaly_score", "v_anomalies_without_alert", "audit_log",
]
# Operator label -> SQL template; {} is the quoted column name and %s the bound value.
BUILDER_OPERATORS = {
    "=": "{} = %s", "<>": "{} <> %s", "<": "{} < %s", "<=": "{} <= %s", ">": "{} > %s", ">=": "{} >= %s",
    "contains": "CAST({} AS TEXT) ILIKE %s", "in list": "{} IN %s",
    "is empty": "{} IS NULL", "is not empty": "{} IS NOT NULL",
}
BUILDER_AGGREGATES = ["COUNT", "SUM", "AVG", "MIN", "MAX"]


def aggregate_alias(func, column):
    """Output name of the builder's aggregate column, e.g. avg_metric_value or row_count for COUNT(*)."""
    return f"{func.lower()}_{column}" if column else "row_count"


def builder_columns(source):
    """Columns of one allowlisted table or view, read from information_schema."""
    if source not in BUILDER_SOURCES:
        raise ValueError(f"{source} is not available in the query builder.")
    return query(ADDON_SQL["builder_columns"], (source,))


def build_query(source, known_columns, columns=(), filters=(), group_by=(), aggregate=None,
                order_by=None, descending=False, limit=100):
    """Compose a SELECT with psycopg2.sql: names are checked against the catalog and quoted, values stay parameters.

    filters: (column, operator, value) triples. aggregate: (function, column or None for COUNT(*)).
    Returns (composed SQL, params).
    """
    known = set(known_columns)

    def ident(column):
        if column not in known:
            raise ValueError(f"Unknown column {column!r} for {source}.")
        return pgsql.Identifier(column)

    if source not in BUILDER_SOURCES:
        raise ValueError(f"{source} is not available in the query builder.")
    output = list(group_by) if (group_by or aggregate) else list(columns)
    select_items = [ident(c) for c in output]
    agg_alias = None
    if aggregate:
        func, agg_column = aggregate
        if func not in BUILDER_AGGREGATES:
            raise ValueError(f"Unknown aggregate {func!r}.")
        if agg_column is None and func != "COUNT":
            raise ValueError(f"{func} needs a column.")
        agg_alias = aggregate_alias(func, agg_column)
        target = ident(agg_column) if agg_column else pgsql.SQL("*")
        select_items.append(pgsql.SQL("{}({}) AS {}").format(pgsql.SQL(func), target, pgsql.Identifier(agg_alias)))
    elif group_by:
        raise ValueError("Pick an aggregate to use GROUP BY.")
    query_sql = pgsql.SQL("SELECT {} FROM {}").format(
        pgsql.SQL(", ").join(select_items) if select_items else pgsql.SQL("*"), pgsql.Identifier(source))

    params = []
    conditions = []
    for column, operator, value in filters:
        if operator not in BUILDER_OPERATORS:
            raise ValueError(f"Unknown operator {operator!r}.")
        conditions.append(pgsql.SQL(BUILDER_OPERATORS[operator]).format(ident(column)))
        if operator == "contains":
            params.append(f"%{value}%")
        elif operator == "in list":
            params.append(tuple(v.strip() for v in str(value).split(",") if v.strip()) or ("",))
        elif operator not in ("is empty", "is not empty"):
            params.append(value)
    if conditions:
        query_sql += pgsql.SQL(" WHERE ") + pgsql.SQL(" AND ").join(conditions)
    if group_by:
        query_sql += pgsql.SQL(" GROUP BY ") + pgsql.SQL(", ").join(ident(c) for c in group_by)
    if order_by:
        order_ident = pgsql.Identifier(order_by) if order_by == agg_alias else ident(order_by)
        query_sql += pgsql.SQL(" ORDER BY {} {}").format(order_ident, pgsql.SQL("DESC" if descending else "ASC"))
    query_sql += pgsql.SQL(" LIMIT %s")
    params.append(max(1, min(int(limit), 10000)))
    return query_sql, tuple(params)


def run_builder(query_sql, params, max_rows=10000):
    """Run a composed builder query read-only; returns (SQL text as sent, dataframe)."""
    with readonly_cursor() as cur:
        text = cur.mogrify(query_sql, params).decode()
        cur.execute(query_sql, params)
        return text, frame(cur, max_rows)


# ---------- Sandbox: run data-changing SQL, see the effect, then always roll back ----------
SandboxStep = namedtuple("SandboxStep", "statement rowcount result error")


def run_sandbox(text):
    """Run up to 10 statements in one transaction, record each result, then ROLLBACK.

    Returns (steps, counts_inside, counts_after): table row counts seen inside the transaction
    and from a fresh connection afterwards, which match the counts before because nothing was committed.
    """
    statements = sql_guard.sandbox_statements(text)
    steps = []
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(ADDON_SQL["statement_timeout"], ("5000",))
            for statement in statements:
                cur.execute("SAVEPOINT sandbox_step")
                try:
                    cur.execute(statement)
                except psycopg2.Error as exc:
                    cur.execute("ROLLBACK TO SAVEPOINT sandbox_step")
                    steps.append(SandboxStep(statement, None, None, exc))
                    break
                steps.append(SandboxStep(statement, cur.rowcount, frame(cur, 200) if cur.description else None, None))
            cur.execute(ADDON_SQL["table_counts"])
            counts_inside = frame(cur)
    finally:
        conn.rollback()
        conn.close()
    return steps, counts_inside, query(ADDON_SQL["table_counts"])


# ---------- AI Insights ----------
def ml_readings():
    """All readings with device names and whether a threshold alert exists."""
    return query(ADDON_SQL["ml_readings"])


def save_scores(cur, model_name, scores):
    """Upsert (metric_id, score, is_anomaly) rows for one model using the caller's cursor."""
    rows = [(int(m), model_name, float(s), bool(f)) for m, s, f in scores]
    execute_values(cur, ADDON_SQL["ml_score_upsert"], rows)
    return len(rows)


def save_model_scores(model_name, scores):
    """Save one model's scores in their own committed transaction."""
    with connection() as conn, conn.cursor() as cur:
        return save_scores(cur, model_name, scores)


# ---------- Audit ledger ----------
def ledger_try_change(kind):
    """Try a direct UPDATE, DELETE or TRUNCATE on audit_log; return the refusal (always rolled back)."""
    conn = connect(privileged=True)  # a demo that always rolls back, also for read-only managers
    try:
        with conn.cursor() as cur:
            cur.execute(ADDON_SQL[f"ledger_try_{kind}"])
        return None
    except psycopg2.Error as exc:
        return exc
    finally:
        conn.rollback()
        conn.close()


def ledger_tamper(audit_id, mode):
    """Tamper with one block inside a transaction, verify, then roll back.

    mode: "edit" changes a value, "delete" removes the block, "forge" edits and then rehashes every later block.
    Returns a dict with the verification and head hash during the tamper and after the rollback.
    """
    conn = connect(privileged=True)  # a demo that always rolls back, also for read-only managers
    try:
        with conn.cursor() as cur:
            cur.execute(ADDON_SQL["ledger_head"])
            head_before = cur.fetchone()
            cur.execute(ADDON_SQL["ledger_disable_guard"])
            cur.execute(ADDON_SQL["ledger_tamper_delete" if mode == "delete" else "ledger_tamper_edit"], (audit_id,))
            if cur.rowcount != 1:
                raise ValueError(f"Ledger row {audit_id} does not exist.")
            if mode == "forge":
                cur.execute(ADDON_SQL["ledger_rows_from"], (audit_id,))
                rows = cur.fetchall()
                prev = rows[0][1]
                for row_id, _ in rows:
                    cur.execute(ADDON_SQL["ledger_rehash"], (prev, prev, row_id))
                    prev = cur.fetchone()[0]
            cur.execute(ADDON_SQL["ledger_verify"])
            verify_during = cur.fetchone()
            cur.execute(ADDON_SQL["ledger_head"])
            head_during = cur.fetchone()
    finally:
        conn.rollback()
        conn.close()
    after = query(ADDON_SQL["ledger_verify"]).iloc[0]
    return {
        "head_before": head_before, "head_during": head_during,
        "verify_during": verify_during, "verify_after": tuple(after),
    }


# ---------- Report Center ----------
REPORT_SQL = {
    # Headline numbers for the status report, one row per indicator.
    "kpi_summary": """SELECT 'Devices' AS indicator, COUNT(*)::text AS value FROM network_device
UNION ALL SELECT 'Devices not UP', COUNT(*)::text FROM network_device WHERE status <> 'UP'
UNION ALL SELECT 'Open alerts', COUNT(*)::text FROM alert WHERE alert_status = 'OPEN'
UNION ALL SELECT 'Open critical alerts', COUNT(*)::text FROM alert WHERE alert_status = 'OPEN' AND severity = 'CRITICAL'
UNION ALL SELECT 'Open incidents', COUNT(*)::text FROM v_open_incidents
UNION ALL SELECT 'Average resolution (minutes)',
       COALESCE(ROUND(AVG(EXTRACT(EPOCH FROM resolution_time) / 60)::numeric, 1)::text, '-')
       FROM v_incident_resolution_time
UNION ALL SELECT 'Audit ledger',
       CASE WHEN is_valid THEN 'valid, ' || rows_checked || ' rows' ELSE 'BROKEN at row ' || first_broken_id END
       FROM fn_verify_audit_chain()""",
    # Device inventory in id order.
    "device_inventory": "SELECT device_id, device_name, device_type, management_ip, status FROM network_device ORDER BY device_id",
    # Open and in-progress incidents with their alert counts.
    "open_incidents": """SELECT incident_id, description, priority, incident_status, opened_at, alert_count
FROM v_open_incidents ORDER BY opened_at""",
    # One incident's header row, with its derived resolution time.
    "report_incident": """SELECT incident_id, description, priority, incident_status, opened_at, resolved_at,
       resolved_at - opened_at AS resolution_time
FROM incident WHERE incident_id = %s""",
    # Who and where the report was generated, for its header.
    "report_meta": "SELECT current_database() AS database, current_user AS db_user, now() AS generated_at",
}

# Status report section title -> ("sql", REPORT_SQL key) or ("query", named query id in db/queries.sql).
STATUS_REPORT_SECTIONS = {
    "KPI summary": ("sql", "kpi_summary"),
    "Device inventory": ("sql", "device_inventory"),
    "Open incidents": ("sql", "open_incidents"),
    "Devices ranked by alerts": ("query", "2"),
    "Resolution time by priority": ("query", "4"),
    "Unassigned alerts": ("query", "8"),
    "Devices with no recent metrics": ("query", "9"),
    "Anomalies missed by thresholds": ("query", "11"),
}


def report_section(title, kind, key, params=()):
    """Run one report section; returns (title, SQL text, dataframe)."""
    sql_text = REPORT_SQL[key] if kind == "sql" else named_queries()[key].sql
    return title, sql_text, query(sql_text, params)


def incident_report_sections(incident_id):
    """Incident header, its trace to devices (Query 10) and its ledger trail (Query 12)."""
    return [
        report_section("Incident", "sql", "report_incident", (incident_id,)),
        report_section("Trace to devices (Query 10)", "query", "10", (incident_id,)),
        report_section("Audit ledger trail (Query 12)", "query", "12", (incident_id,)),
    ]


# ---------- Time-period analysis & period reports ----------
# All queries accept (start_ts, end_ts) except period_trend which accepts (bucket, start_ts, end_ts)
# and period_alerts_filtered which accepts dynamic filter clauses.
# NOTE: On app_user, only select (user_id, username, full_name, role, is_active) so noc_readonly can run them.
ANALYSIS_SQL = {
    "period_summary": """SELECT
       COUNT(*) AS total_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'WARNING') AS warning_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'INFO') AS info_alerts,
       COUNT(*) FILTER (WHERE a.alert_status = 'OPEN') AS open_alerts,
       COUNT(*) FILTER (WHERE a.alert_status = 'ACKNOWLEDGED') AS ack_alerts,
       COUNT(*) FILTER (WHERE a.alert_status = 'RESOLVED') AS resolved_alerts,
       COUNT(*) FILTER (WHERE a.incident_id IS NOT NULL) AS grouped_alerts,
       (SELECT COUNT(*) FROM alert a2
        JOIN alert_sla s ON s.severity = a2.severity
        WHERE a2.created_at >= %s AND a2.created_at <= %s
          AND a2.alert_status = 'OPEN'
          AND a2.created_at < now() - make_interval(mins => s.ack_minutes)) AS sla_breaches,
       (SELECT COUNT(*) FROM incident i
        WHERE i.opened_at >= %s AND i.opened_at <= %s) AS incidents_opened,
       (SELECT COUNT(*) FROM incident i
        WHERE i.opened_at >= %s AND i.opened_at <= %s AND i.resolved_at IS NOT NULL) AS incidents_resolved,
       (SELECT ROUND(AVG(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60)::numeric, 1)
        FROM incident i
        WHERE i.opened_at >= %s AND i.opened_at <= %s AND i.resolved_at IS NOT NULL) AS avg_resolution_minutes
FROM alert a
WHERE a.created_at >= %s AND a.created_at <= %s""",
    "period_kpi_rows": """WITH window_bounds AS (
    SELECT %s::timestamptz AS start_ts, %s::timestamptz AS end_ts
)
SELECT 'Total alerts' AS indicator, COUNT(*)::text AS value
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts
UNION ALL SELECT 'Critical alerts', COUNT(*)::text
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts AND a.severity = 'CRITICAL'
UNION ALL SELECT 'Warning alerts', COUNT(*)::text
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts AND a.severity = 'WARNING'
UNION ALL SELECT 'Open alerts', COUNT(*)::text
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts AND a.alert_status = 'OPEN'
UNION ALL SELECT 'Acknowledged alerts', COUNT(*)::text
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts AND a.alert_status = 'ACKNOWLEDGED'
UNION ALL SELECT 'Resolved alerts', COUNT(*)::text
FROM alert a, window_bounds w WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts AND a.alert_status = 'RESOLVED'
UNION ALL SELECT 'SLA breaches (still open)', COUNT(*)::text
FROM alert a JOIN alert_sla s USING (severity), window_bounds w
WHERE a.created_at >= w.start_ts AND a.created_at <= w.end_ts
  AND a.alert_status = 'OPEN'
  AND a.created_at < now() - make_interval(mins => s.ack_minutes)
UNION ALL SELECT 'Incidents opened', COUNT(*)::text
FROM incident i, window_bounds w WHERE i.opened_at >= w.start_ts AND i.opened_at <= w.end_ts
UNION ALL SELECT 'Incidents resolved', COUNT(*)::text
FROM incident i, window_bounds w WHERE i.opened_at >= w.start_ts AND i.opened_at <= w.end_ts AND i.resolved_at IS NOT NULL
UNION ALL SELECT 'Avg resolution (minutes)',
       COALESCE(ROUND(AVG(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60)::numeric, 1)::text, '-')
FROM incident i, window_bounds w WHERE i.opened_at >= w.start_ts AND i.opened_at <= w.end_ts AND i.resolved_at IS NOT NULL""",
    "period_trend": """SELECT date_trunc(%s, a.created_at) AS bucket, a.severity, COUNT(*) AS alerts
FROM alert a
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY 1, 2
ORDER BY 1, 2""",
    "period_severity_counts": """SELECT a.severity, COUNT(*) AS alerts
FROM alert a
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY a.severity
ORDER BY CASE a.severity WHEN 'CRITICAL' THEN 1 WHEN 'WARNING' THEN 2 ELSE 3 END""",
    "period_status_counts": """SELECT a.alert_status, COUNT(*) AS alerts
FROM alert a
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY a.alert_status
ORDER BY CASE a.alert_status WHEN 'OPEN' THEN 1 WHEN 'ACKNOWLEDGED' THEN 2 ELSE 3 END""",
    "period_top_devices": """SELECT d.device_name,
       d.device_type,
       COALESCE(p.vendor, 'Unknown') AS vendor,
       COALESCE(p.model, 'Unknown') AS model,
       COALESCE(p.site, 'Unknown') AS site,
       COUNT(*) AS total_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'WARNING') AS warning_alerts,
       COUNT(*) FILTER (WHERE a.alert_status = 'OPEN') AS open_alerts,
       ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0), 1) AS share_pct
FROM alert a
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
LEFT JOIN device_profile p USING (device_id)
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY d.device_id, d.device_name, d.device_type, p.vendor, p.model, p.site
ORDER BY total_alerts DESC, critical_alerts DESC, d.device_name""",
    "period_top_models": """SELECT COALESCE(p.vendor, 'Unknown') AS vendor,
       COALESCE(p.model, 'Unknown') AS model,
       COUNT(DISTINCT d.device_id) AS device_count,
       COUNT(*) AS total_alerts,
       ROUND(COUNT(*)::numeric / NULLIF(COUNT(DISTINCT d.device_id), 0), 1) AS alerts_per_device,
       COUNT(*) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts,
       COUNT(*) FILTER (WHERE a.severity = 'WARNING') AS warning_alerts,
       ROUND(100.0 * COUNT(*) / NULLIF(SUM(COUNT(*)) OVER (), 0), 1) AS share_pct
FROM alert a
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
LEFT JOIN device_profile p USING (device_id)
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY p.vendor, p.model
ORDER BY total_alerts DESC, alerts_per_device DESC, p.model""",
    "period_top_operators": """SELECT COALESCE(u.full_name, 'Unassigned') AS operator_name,
       COALESCE(u.username, '-') AS username,
       COUNT(DISTINCT i.incident_id) AS incidents_handled,
       COUNT(DISTINCT i.incident_id) FILTER (WHERE i.resolved_at IS NOT NULL) AS incidents_resolved,
       COUNT(DISTINCT a.alert_id) AS alerts_handled,
       ROUND(AVG(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60)
             FILTER (WHERE i.resolved_at IS NOT NULL)::numeric, 1) AS avg_resolution_minutes
FROM incident i
LEFT JOIN incident_owner o ON o.incident_id = i.incident_id
LEFT JOIN app_user u ON u.user_id = o.user_id
LEFT JOIN alert a ON a.incident_id = i.incident_id
WHERE i.opened_at >= %s AND i.opened_at <= %s
GROUP BY u.user_id, u.full_name, u.username
ORDER BY incidents_handled DESC, alerts_handled DESC, operator_name""",
    "period_resources_thresholds": """SELECT m.metric_type AS resource,
       COUNT(*) AS total_readings,
       COUNT(a.alert_id) AS threshold_crossings,
       COUNT(a.alert_id) FILTER (WHERE a.severity = 'WARNING') AS warning_crossings,
       COUNT(a.alert_id) FILTER (WHERE a.severity = 'CRITICAL') AS critical_crossings,
       ROUND(100.0 * COUNT(a.alert_id) / NULLIF(COUNT(*), 0), 2) AS crossing_rate_pct,
       ROUND(MAX(m.metric_value)::numeric, 2) AS max_value,
       ROUND(AVG(m.metric_value)::numeric, 2) AS avg_value
FROM monitoring_metric m
LEFT JOIN alert a ON a.metric_id = m.metric_id
WHERE m.recorded_at >= %s AND m.recorded_at <= %s
  AND m.metric_type IN ('cpu_percent', 'memory_percent', 'latency_ms', 'packet_loss_percent')
GROUP BY m.metric_type
ORDER BY threshold_crossings DESC, crossing_rate_pct DESC, m.metric_type""",
    "period_device_resource_matrix": """SELECT d.device_name,
       m.metric_type AS resource,
       COUNT(*) AS threshold_crossings
FROM alert a
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
WHERE a.created_at >= %s AND a.created_at <= %s
GROUP BY d.device_name, m.metric_type
ORDER BY d.device_name, m.metric_type""",
    "period_resolution_by_priority": """SELECT i.priority,
       COUNT(*) AS incidents,
       COUNT(*) FILTER (WHERE i.resolved_at IS NOT NULL) AS resolved,
       ROUND(AVG(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60)
             FILTER (WHERE i.resolved_at IS NOT NULL)::numeric, 1) AS avg_minutes,
       ROUND(MAX(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60)
             FILTER (WHERE i.resolved_at IS NOT NULL)::numeric, 1) AS max_minutes
FROM incident i
WHERE i.opened_at >= %s AND i.opened_at <= %s
GROUP BY i.priority
ORDER BY CASE i.priority WHEN 'CRITICAL' THEN 1 WHEN 'HIGH' THEN 2 WHEN 'MEDIUM' THEN 3 ELSE 4 END""",
    "period_alerts_detail": """SELECT a.alert_id,
       a.created_at,
       a.severity,
       a.alert_status,
       d.device_name,
       COALESCE(p.vendor, 'Unknown') AS vendor,
       COALESCE(p.model, 'Unknown') AS model,
       m.metric_type AS resource,
       m.metric_value,
       a.incident_id,
       a.message
FROM alert a
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
LEFT JOIN device_profile p USING (device_id)
WHERE a.created_at >= %s AND a.created_at <= %s
ORDER BY a.created_at DESC
LIMIT 500""",
    "period_incidents_detail": """SELECT i.incident_id,
       i.description,
       i.priority,
       i.incident_status,
       COALESCE(u.full_name, 'Unassigned') AS handled_by,
       i.opened_at,
       i.resolved_at,
       ROUND(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60, 1) AS resolution_minutes,
       COUNT(a.alert_id) AS alert_count
FROM incident i
LEFT JOIN incident_owner o ON o.incident_id = i.incident_id
LEFT JOIN app_user u ON u.user_id = o.user_id
LEFT JOIN alert a ON a.incident_id = i.incident_id
WHERE i.opened_at >= %s AND i.opened_at <= %s
GROUP BY i.incident_id, u.full_name
ORDER BY i.opened_at DESC
LIMIT 500""",
    "filter_options": """SELECT
       ARRAY(SELECT DISTINCT device_name FROM network_device ORDER BY device_name) AS devices,
       ARRAY(SELECT DISTINCT model FROM device_profile ORDER BY model) AS models,
       ARRAY(SELECT DISTINCT vendor FROM device_profile ORDER BY vendor) AS vendors""",
}


def query_period_alerts(start_ts, end_ts, devices=(), models=(), resources=(), severities=(), statuses=(), limit=500):
    """Dynamic parameterized query for alerts within a time window and optional filters.

    Returns (sql_text, dataframe).
    """
    conditions = ["a.created_at >= %s", "a.created_at <= %s"]
    params = [start_ts, end_ts]
    if devices:
        conditions.append("d.device_name = ANY(%s)")
        params.append(list(devices))
    if models:
        conditions.append("p.model = ANY(%s)")
        params.append(list(models))
    if resources:
        conditions.append("m.metric_type = ANY(%s)")
        params.append(list(resources))
    if severities:
        conditions.append("a.severity = ANY(%s)")
        params.append(list(severities))
    if statuses:
        conditions.append("a.alert_status = ANY(%s)")
        params.append(list(statuses))
    params.append(max(1, min(int(limit), 5000)))
    sql_text = (
        "SELECT a.alert_id, a.created_at, a.severity, a.alert_status, "
        "d.device_name, COALESCE(p.vendor, 'Unknown') AS vendor, COALESCE(p.model, 'Unknown') AS model, "
        "m.metric_type AS resource, m.metric_value, a.incident_id, a.message\n"
        "FROM alert a\n"
        "JOIN monitoring_metric m USING (metric_id)\n"
        "JOIN network_device d USING (device_id)\n"
        "LEFT JOIN device_profile p USING (device_id)\n"
        f"WHERE {' AND '.join(conditions)}\n"
        "ORDER BY a.created_at DESC\n"
        "LIMIT %s"
    )
    with connection() as conn, conn.cursor() as cur:
        rendered = cur.mogrify(sql_text, tuple(params)).decode()
        cur.execute(sql_text, tuple(params))
        return rendered, frame(cur)


# Time-period report sections: title -> ANALYSIS_SQL key (all take (start_ts, end_ts)).
PERIOD_REPORT_SECTIONS = {
    "Period KPI summary": "period_kpi_rows",
    "Devices with most alerts": "period_top_devices",
    "Models & vendors with most alerts": "period_top_models",
    "Operators handling incidents": "period_top_operators",
    "Resources crossing thresholds": "period_resources_thresholds",
    "Resolution time by priority": "period_resolution_by_priority",
    "Alerts in period (details)": "period_alerts_detail",
    "Incidents in period (details)": "period_incidents_detail",
}


def period_report_section(title, key, start_ts, end_ts):
    """Run one time-period report section; returns (title, SQL text, dataframe)."""
    sql_text = ANALYSIS_SQL[key]
    return title, sql_text, query(sql_text, (start_ts, end_ts))

