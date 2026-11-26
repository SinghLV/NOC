-- 1. Join network_link to network_device twice to show readable endpoints.
SELECT l.link_id, s.device_name AS source_device, t.device_name AS target_device, l.bandwidth, l.link_status
FROM network_link l JOIN network_device s ON s.device_id=l.source_device_id JOIN network_device t ON t.device_id=l.target_device_id;
-- 2. Rank devices by alerts using the aggregate view.
SELECT device_id, device_name, alert_count, RANK() OVER (ORDER BY alert_count DESC) AS alert_rank FROM v_device_alert_counts ORDER BY alert_rank, device_name;
-- 3. Open incidents grouped by priority using the open incident view.
SELECT priority, COUNT(*) AS incident_count, SUM(alert_count) AS alert_count FROM v_open_incidents GROUP BY priority ORDER BY priority;
-- 4. Average and maximum resolved duration by priority, expressed in minutes.
SELECT priority, ROUND(AVG(EXTRACT(EPOCH FROM resolution_time)/60)::numeric,2) AS avg_minutes, ROUND(MAX(EXTRACT(EPOCH FROM resolution_time)/60)::numeric,2) AS max_minutes FROM v_incident_resolution_time GROUP BY priority ORDER BY priority;
-- 5. Interfaces that do not yet have an IP address.
SELECT di.interface_id, d.device_name, di.interface_name FROM device_interface di JOIN network_device d USING(device_id) LEFT JOIN ip_address ip USING(interface_id) WHERE ip.ip_id IS NULL;
-- 6. Count links for every VLAN, including VLANs with no links.
SELECT v.vlan_id, v.vlan_name, v.vlan_number, COUNT(lv.link_id) AS link_count FROM vlan v LEFT JOIN link_vlan lv USING(vlan_id) GROUP BY v.vlan_id ORDER BY v.vlan_number;
-- 7. Latest metric for every device and metric type using a window function.
SELECT device_id, device_name, metric_type, metric_value, recorded_at FROM (SELECT m.*, d.device_name, ROW_NUMBER() OVER(PARTITION BY m.device_id,m.metric_type ORDER BY m.recorded_at DESC,m.metric_id DESC) AS rn FROM monitoring_metric m JOIN network_device d USING(device_id)) ranked WHERE rn=1 ORDER BY device_name,metric_type;
-- 8. Alerts that have not yet been grouped into an incident.
SELECT alert_id, severity, message, alert_status, created_at FROM alert WHERE incident_id IS NULL ORDER BY created_at DESC;
-- 9. Devices without a reading during the last six hours.
SELECT d.device_id, d.device_name FROM network_device d WHERE NOT EXISTS (SELECT 1 FROM monitoring_metric m WHERE m.device_id=d.device_id AND m.recorded_at >= now()-interval '6 hours') ORDER BY d.device_name;
-- 10. Complete incident-to-device trace for a selected incident; bind incident_id.
SELECT i.incident_id, i.description, a.alert_id, a.severity, m.metric_id, m.metric_type, m.metric_value, m.recorded_at, d.device_id, d.device_name FROM incident i JOIN alert a USING(incident_id) JOIN monitoring_metric m USING(metric_id) JOIN network_device d USING(device_id) WHERE i.incident_id=%s ORDER BY a.alert_id;
