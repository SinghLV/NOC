-- NOC Monitoring and Incident Management System: Named Report Queries
-- All queries use ANSI SQL / PostgreSQL syntax with explicit joins and window functions.
-- Each block starts with "-- Query <id>: <title>" and an "-- Explanation:" line.
-- The Reports screen reads this file directly, so the SQL shown in the app is exactly this SQL.

-- Query 1: Links with readable source and target device names
-- Explanation: Shows every link with its two device names by joining network_device twice, once for each end.
-- Relational Algebra: π link_id, s.device_name, t.device_name, bandwidth, link_status (network_link ⨝_{source_device_id=s.device_id} ρ_s(network_device) ⨝_{target_device_id=t.device_id} ρ_t(network_device))
SELECT l.link_id,
       s.device_name AS source_device,
       t.device_name AS target_device,
       l.bandwidth,
       l.link_status
FROM network_link l
JOIN network_device s ON s.device_id = l.source_device_id
JOIN network_device t ON t.device_id = l.target_device_id
ORDER BY l.link_id;

-- Query 2: Devices ranked by number of generated alerts
-- Explanation: Ranks devices by how many alerts their readings raised, using the v_device_alert_counts view and RANK().
-- Relational Algebra: τ_{alert_rank ASC} (π device_id, device_name, alert_count, RANK() OVER (ORDER BY alert_count DESC) (v_device_alert_counts))
SELECT device_id,
       device_name,
       alert_count,
       RANK() OVER (ORDER BY alert_count DESC) AS alert_rank
FROM v_device_alert_counts
ORDER BY alert_rank, device_name;

-- Query 3: Open incidents grouped by priority with aggregate alert counts
-- Explanation: Counts open and in-progress incidents per priority and the alerts attached to them, using the v_open_incidents view.
-- Relational Algebra: γ_{priority; COUNT(incident_id)->incident_count, SUM(alert_count)->alert_count} (v_open_incidents)
SELECT priority,
       COUNT(*) AS incident_count,
       COALESCE(SUM(alert_count), 0) AS alert_count
FROM v_open_incidents
GROUP BY priority
ORDER BY CASE priority
  WHEN 'CRITICAL' THEN 1
  WHEN 'HIGH' THEN 2
  WHEN 'MEDIUM' THEN 3
  WHEN 'LOW' THEN 4
  ELSE 5 END;

-- Query 4: Average and maximum resolution time per priority in minutes
-- Explanation: Average and longest time to resolve incidents per priority, in minutes, derived from the v_incident_resolution_time view.
-- Relational Algebra: γ_{priority; ROUND(AVG(EPOCH/60))->avg_minutes, ROUND(MAX(EPOCH/60))->max_minutes} (v_incident_resolution_time)
SELECT priority,
       ROUND(AVG(EXTRACT(EPOCH FROM resolution_time) / 60)::numeric, 2) AS avg_minutes,
       ROUND(MAX(EXTRACT(EPOCH FROM resolution_time) / 60)::numeric, 2) AS max_minutes
FROM v_incident_resolution_time
GROUP BY priority
ORDER BY avg_minutes DESC;

-- Query 5: Interfaces that do not have any IP address assigned (1NF verification)
-- Explanation: Finds interfaces with no IP address: the LEFT JOIN keeps every interface and IS NULL picks the ones with no match.
-- Relational Algebra: π di.interface_id, d.device_name, di.interface_name (σ_{ip_id IS NULL} (device_interface ⨝ network_device ⟕ ip_address))
SELECT di.interface_id,
       d.device_name,
       di.interface_name
FROM device_interface di
JOIN network_device d USING (device_id)
LEFT JOIN ip_address ip USING (interface_id)
WHERE ip.ip_id IS NULL
ORDER BY d.device_name, di.interface_name;

-- Query 6: VLAN usage: link count per VLAN (including VLANs carrying 0 links)
-- Explanation: Counts how many links carry each VLAN; the LEFT JOIN keeps VLANs that no link carries, with a count of 0.
-- Relational Algebra: γ_{vlan_id, vlan_name, vlan_number; COUNT(link_id)->link_count} (vlan ⟕ link_vlan)
SELECT v.vlan_id,
       v.vlan_name,
       v.vlan_number,
       COUNT(lv.link_id) AS link_count
FROM vlan v
LEFT JOIN link_vlan lv USING (vlan_id)
GROUP BY v.vlan_id, v.vlan_name, v.vlan_number
ORDER BY v.vlan_number;

-- Query 7: Latest reading per device and metric type using partition window function
-- Explanation: Picks the newest reading for each device and metric type with ROW_NUMBER() OVER (PARTITION BY device, metric type).
-- Relational Algebra: π device_id, device_name, metric_type, metric_value, recorded_at (σ_{rn=1} (π ... ROW_NUMBER() OVER(PARTITION BY device_id, metric_type ORDER BY recorded_at DESC) (monitoring_metric ⨝ network_device)))
SELECT device_id,
       device_name,
       metric_type,
       metric_value,
       recorded_at
FROM (
  SELECT m.*,
         d.device_name,
         ROW_NUMBER() OVER (PARTITION BY m.device_id, m.metric_type ORDER BY m.recorded_at DESC, m.metric_id DESC) AS rn
  FROM monitoring_metric m
  JOIN network_device d USING (device_id)
) ranked
WHERE rn = 1
ORDER BY device_name, metric_type;

-- Query 7b: Latest readings for one device (index demonstration for Query 7)
-- Explanation: Filters one device and sorts by newest first, which matches idx_metric_device_time (device_id, recorded_at DESC), so PostgreSQL reads the index instead of the whole table.
-- Relational Algebra: τ_{recorded_at DESC} (σ_{device_id=%s} (monitoring_metric)), first 10 rows
SELECT metric_type,
       metric_value,
       recorded_at
FROM monitoring_metric
WHERE device_id = %s
ORDER BY recorded_at DESC
LIMIT 10;

-- Query 8: Active alerts not linked to any incident
-- Explanation: Lists alerts that are not part of any incident yet; these are the candidates for grouping.
-- Relational Algebra: σ_{incident_id IS NULL} (alert)
SELECT alert_id,
       severity,
       message,
       alert_status,
       created_at
FROM alert
WHERE incident_id IS NULL
ORDER BY created_at DESC;

-- Query 9: Devices with no monitoring readings recorded in the last 6 hours (Set Difference)
-- Explanation: Finds devices that sent no reading in the last 6 hours, using a correlated NOT EXISTS subquery.
-- Relational Algebra: π device_id, device_name (network_device) - π device_id, device_name (σ_{recorded_at >= now() - 6h} (monitoring_metric ⨝ network_device))
SELECT d.device_id,
       d.device_name
FROM network_device d
WHERE NOT EXISTS (
  SELECT 1
  FROM monitoring_metric m
  WHERE m.device_id = d.device_id
    AND m.recorded_at >= now() - INTERVAL '6 hours'
)
ORDER BY d.device_name;

-- Query 10: Complete incident-to-device root cause trace for an incident
-- Explanation: Traces one incident to its alerts, the metric readings that raised them and the devices that sent them (4-table join).
-- Relational Algebra: π incident_id, description, alert_id, severity, metric_id, metric_type, metric_value, recorded_at, device_id, device_name (σ_{incident_id=%s} (incident ⨝ alert ⨝ monitoring_metric ⨝ network_device))
SELECT i.incident_id,
       i.description,
       a.alert_id,
       a.severity,
       m.metric_id,
       m.metric_type,
       m.metric_value,
       m.recorded_at,
       d.device_id,
       d.device_name
FROM incident i
JOIN alert a USING (incident_id)
JOIN monitoring_metric m USING (metric_id)
JOIN network_device d USING (device_id)
WHERE i.incident_id = %s
ORDER BY a.alert_id;

-- Query 11: Anomaly readings that static thresholds missed (ML innovation over static rules)
-- Explanation: Readings the anomaly model flagged that never crossed a fixed threshold, so the trigger raised no alert for them.
-- Relational Algebra: π anomaly_id, model_name, score, metric_id, device_id, device_name, metric_type, metric_value, recorded_at (v_anomalies_without_alert)
SELECT anomaly_id,
       model_name,
       score,
       metric_id,
       device_id,
       device_name,
       metric_type,
       metric_value,
       recorded_at
FROM v_anomalies_without_alert
ORDER BY score DESC;

-- Query 12: Audit ledger trail for one incident in hash-linked chronological order
-- Explanation: The hash-chained audit trail for one incident, oldest first; each row stores the hash of the row before it.
-- Relational Algebra: σ_{entity_type='INCIDENT' ∧ entity_id=%s} (audit_log)
SELECT audit_id,
       entity_type,
       entity_id,
       action,
       old_value,
       new_value,
       logged_at,
       prev_hash,
       record_hash
FROM audit_log
WHERE entity_type = 'INCIDENT' AND entity_id = %s
ORDER BY audit_id ASC;

-- Query 13: Alerts past their response-time target (SLA breaches)
-- Explanation: Open alerts nobody acknowledged within the time set for their severity in alert_sla, longest-waiting first.
-- Relational Algebra: τ_{minutes_open - sla_minutes DESC} (v_sla_breaches), where v_sla_breaches = σ_{alert_status='OPEN' ∧ created_at < now() - ack_minutes} (alert ⨝ alert_sla ⨝ monitoring_metric ⨝ network_device)
SELECT alert_id,
       severity,
       device_name,
       metric_type,
       metric_value,
       created_at,
       sla_minutes,
       minutes_open
FROM v_sla_breaches
ORDER BY minutes_open - sla_minutes DESC;
