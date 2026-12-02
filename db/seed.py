"""Load deterministic demonstration data; every alert is produced by the DB trigger."""
import csv
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2 import sql as pgsql

ROOT = Path(__file__).resolve().parents[1]

DEVICES = [
    ("core-rtr-01", "Router", "10.0.0.1", "UP"),
    ("core-rtr-02", "Router", "10.0.0.2", "UP"),
    ("fw-edge-01", "Firewall", "10.0.0.3", "UP"),
    ("fw-edge-02", "Firewall", "10.0.0.4", "DEGRADED"),
    ("dist-sw-01", "Distribution Switch", "10.0.1.1", "UP"),
    ("dist-sw-02", "Distribution Switch", "10.0.1.2", "UP"),
    ("dist-sw-03", "Distribution Switch", "10.0.1.3", "DOWN"),
    ("dist-sw-04", "Distribution Switch", "10.0.1.4", "UP"),
    ("access-sw-01", "Access Switch", "10.0.2.1", "UP"),
    ("access-sw-02", "Access Switch", "10.0.2.2", "UP"),
    ("access-sw-03", "Access Switch", "10.0.2.3", "MAINTENANCE"),
    ("access-sw-04", "Access Switch", "10.0.2.4", "UP"),
]

VLANS = [
    ("users", 10),
    ("voice", 20),
    ("servers", 30),
    ("guest", 40),
    ("cameras", 50),
    ("management", 99),
]

EDGES = [
    (1, 3), (2, 4), (1, 2), (3, 5), (3, 6),
    (4, 7), (4, 8), (5, 6), (5, 9), (6, 10),
    (6, 11), (8, 12), (7, 8), (2, 3),
]


def seed_database(dsn: str | None = None) -> dict:
    random.seed(42)
    load_dotenv(ROOT / ".env")
    if not dsn:
        dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL is required. Copy .env.example to .env and export it.")

    ground_truth_records = []

    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            # 1. Ensure core schema and extensions exist
            cur.execute("SELECT to_regclass('public.network_device')")
            if cur.fetchone()[0] is None:
                cur.execute((ROOT / "db/schema.sql").read_text())

            # extensions.sql is idempotent (IF NOT EXISTS / OR REPLACE), so it runs on every seed.
            cur.execute((ROOT / "db/extensions.sql").read_text())

            # 2. Reset tables cleanly (disable audit protection during seed reset only)
            cur.execute("ALTER TABLE audit_log DISABLE TRIGGER trg_audit_no_truncate;")
            cur.execute("ALTER TABLE audit_log DISABLE TRIGGER trg_audit_no_change;")
            cur.execute("""
                TRUNCATE TABLE
                  anomaly_score,
                  audit_log,
                  alert,
                  link_vlan,
                  ip_address,
                  monitoring_metric,
                  incident,
                  device_interface,
                  network_link,
                  vlan,
                  network_device
                RESTART IDENTITY CASCADE
            """)
            cur.execute("ALTER TABLE audit_log ENABLE TRIGGER trg_audit_no_truncate;")
            cur.execute("ALTER TABLE audit_log ENABLE TRIGGER trg_audit_no_change;")

            # 3. Seed 12 Devices
            for name, kind, ip, status in DEVICES:
                cur.execute(
                    "INSERT INTO network_device(device_name, device_type, management_ip, status) VALUES (%s,%s,%s,%s)",
                    (name, kind, ip, status),
                )

            # 4. Seed Interfaces (~30) and IPs (~45)
            # Access switch 4 (device 12, port 3) has no IP address for LEFT JOIN demo
            for d in range(1, 13):
                port_count = 2 if d <= 6 else 3
                for port in range(1, port_count + 1):
                    mac = f"02:00:{d:02x}:{port:02x}:00:{d+port:02x}"
                    if_status = "DOWN" if d == 7 and port == 1 else "UP"
                    cur.execute(
                        "INSERT INTO device_interface(device_id, interface_name, mac_address, status) VALUES (%s,%s,%s,%s) RETURNING interface_id",
                        (d, f"Gi0/{port}", mac, if_status),
                    )
                    interface_id = cur.fetchone()[0]

                    # 1NF demo: multiple IPs per interface
                    if (d, port) == (12, 3):
                        ip_count = 0  # Demonstrates Query 5 (interfaces with no IP)
                    elif (d, port) in {(1, 1), (2, 1), (5, 1)}:
                        ip_count = 3
                    elif (d + port) % 3 == 0:
                        ip_count = 2
                    else:
                        ip_count = 1

                    for n in range(ip_count):
                        cur.execute(
                            "INSERT INTO ip_address(interface_id, ip_address, subnet_mask) VALUES (%s,%s,%s)",
                            (interface_id, f"10.{d}.{port}.{n+10}", "255.255.255.0"),
                        )

            # 5. Seed Links (14 links)
            for idx, (src, dst) in enumerate(EDGES):
                bandwidth = 10000 if src <= 2 or dst <= 2 else (1000 if src <= 6 else 100)
                link_status = "DEGRADED" if idx == 6 else ("DOWN" if idx == 12 else "UP")
                cur.execute(
                    "INSERT INTO network_link(source_device_id, target_device_id, bandwidth, link_status) VALUES (%s,%s,%s,%s)",
                    (src, dst, bandwidth, link_status),
                )

            # 6. Seed VLANs (6 VLANs) and Link_VLAN junction (22 rows)
            for name, number in VLANS:
                cur.execute(
                    "INSERT INTO vlan(vlan_name, vlan_number) VALUES (%s,%s)",
                    (name, number),
                )

            # Assign VLANs 1 to 5 to various links. VLAN 6 (management 99) gets 0 links for Query 6 outer join demo.
            pairs = [(link, vlan) for link in range(1, 15) for vlan in range(1, 6) if (link * 3 + vlan * 7) % 5 != 0][:22]
            for link, vlan in pairs:
                cur.execute(
                    "INSERT INTO link_vlan(link_id, vlan_id) VALUES (%s,%s)",
                    (link, vlan),
                )

            # 7. Seed ~600 Metrics across 48h with injected anomalies
            # 12 devices * 5 metrics * 10 time samples = 600 readings
            metric_types = ["cpu_percent", "memory_percent", "bandwidth_mbps", "latency_ms", "packet_loss_percent"]
            now = datetime.now(timezone.utc)

            # Baselines per device type
            # Core routers: low CPU (25%), medium RAM (45%), high bandwidth (600), low latency (8ms)
            # Access switches: low CPU (12%), low RAM (30%), low bandwidth (50), low latency (15ms)
            injected_anomalies_set = {
                # (device_id, metric_type, sample_idx, injected_value, is_threshold_violation, reason)
                # Obvious spikes (above threshold) -> the trigger raises an alert. They are spread over the 48 hours like a
                # real NOC backlog: the incidents that were resolved happened a day or more ago, the open ones overnight,
                # and the unassigned alerts are the most recent (sample 0 is 0.1-1.5 hours ago, each step about 4.5 hours).
                (1, "cpu_percent", 9, 94.5, True, "Core 1 CPU spike (Threshold + ML)"),
                (1, "memory_percent", 8, 96.5, True, "Core 1 Memory critical (Threshold + ML)"),
                (2, "cpu_percent", 8, 83.2, True, "Core 2 CPU warning (Threshold + ML)"),
                (2, "latency_ms", 6, 280.0, True, "Core 2 Latency critical (Threshold + ML)"),
                (3, "cpu_percent", 6, 91.0, True, "Firewall 1 CPU critical (Threshold + ML)"),
                (3, "packet_loss_percent", 6, 6.2, True, "Firewall 1 Packet loss critical (Threshold + ML)"),
                (4, "memory_percent", 3, 89.0, True, "Firewall 2 Memory warning (Threshold + ML)"),
                (5, "memory_percent", 3, 97.2, True, "Dist switch 1 Memory critical (Threshold + ML)"),
                (5, "cpu_percent", 4, 85.0, True, "Dist switch 1 CPU warning (Threshold + ML)"),
                (7, "cpu_percent", 2, 92.0, True, "Dist switch 3 CPU critical (Threshold + ML)"),
                (7, "packet_loss_percent", 2, 3.5, True, "Dist switch 3 Packet loss warning (Threshold + ML)"),
                (6, "latency_ms", 2, 145.0, True, "Dist switch 2 Latency warning (Threshold + ML)"),
                (8, "cpu_percent", 0, 88.0, True, "Dist switch 4 CPU warning (Threshold + ML)"),
                (9, "packet_loss_percent", 1, 7.8, True, "Access switch 1 Packet loss critical (Threshold + ML)"),
                (10, "latency_ms", 0, 120.0, True, "Access switch 2 Latency warning (Threshold + ML)"),
                (12, "memory_percent", 0, 88.5, True, "Access switch 4 Memory warning (Threshold + ML)"),
                (12, "packet_loss_percent", 1, 4.0, True, "Access switch 4 Packet loss warning (Threshold + ML)"),

                # Subtle anomalies (under threshold, but unusual for that device baseline) -> ML catches, static rules miss
                (9, "cpu_percent", 5, 68.0, False, "Access 1 CPU 68% (normal ~12%, subtle anomaly)"),
                (10, "cpu_percent", 6, 65.5, False, "Access 2 CPU 65% (normal ~12%, subtle anomaly)"),
                (11, "cpu_percent", 4, 72.0, False, "Access 3 CPU 72% (normal ~12%, subtle anomaly)"),
                (8, "memory_percent", 5, 79.5, False, "Dist 4 RAM 79% (normal ~40%, subtle anomaly)"),
                (9, "memory_percent", 6, 78.0, False, "Access 1 RAM 78% (normal ~28%, subtle anomaly)"),
                (1, "latency_ms", 4, 85.0, False, "Core 1 Latency 85ms (normal ~8ms, subtle anomaly)"),
                (4, "latency_ms", 5, 92.0, False, "Firewall 2 Latency 92ms (normal ~10ms, subtle anomaly)"),
                (11, "packet_loss_percent", 3, 1.8, False, "Access 3 Loss 1.8% (normal ~0.05%, subtle anomaly)"),
            }

            anomaly_lookup = {(dev, mtype, sidx): (val, is_thresh, reason)
                              for dev, mtype, sidx, val, is_thresh, reason in injected_anomalies_set}

            for device_id in range(1, 13):
                # Normal baseline per device
                base_cpu = 25.0 if device_id <= 2 else (35.0 if device_id <= 4 else (18.0 if device_id <= 8 else 10.0))
                base_mem = 45.0 if device_id <= 2 else (60.0 if device_id <= 4 else (38.0 if device_id <= 8 else 25.0))
                base_bw = 650.0 if device_id <= 2 else (400.0 if device_id <= 4 else (200.0 if device_id <= 8 else 45.0))
                base_lat = 8.0 if device_id <= 2 else (12.0 if device_id <= 4 else (22.0 if device_id <= 8 else 30.0))
                base_loss = 0.05

                for metric_type in metric_types:
                    for sample_idx in range(10):
                        # Ensure device 12 (access-sw-04) has no readings in last 6 hours for Query 9 demonstration
                        if device_id == 12:
                            hours_ago = 7.0 + (sample_idx * 3.8)
                        else:
                            hours_ago = (sample_idx * 4.5) + random.uniform(0.1, 1.5)

                        recorded_at = now - timedelta(hours=hours_ago)

                        key = (device_id, metric_type, sample_idx)
                        if key in anomaly_lookup:
                            val, is_thresh, reason = anomaly_lookup[key]
                            kind = "threshold" if is_thresh else "subtle"
                        else:
                            kind = "normal"
                            reason = "normal"
                            if metric_type == "cpu_percent":
                                val = max(5.0, min(75.0, base_cpu + random.gauss(0, 4.0)))
                            elif metric_type == "memory_percent":
                                val = max(10.0, min(80.0, base_mem + random.gauss(0, 3.5)))
                            elif metric_type == "bandwidth_mbps":
                                val = max(10.0, min(950.0, base_bw + random.gauss(0, 30.0)))
                            elif metric_type == "latency_ms":
                                val = max(2.0, min(70.0, base_lat + random.gauss(0, 4.0)))
                            else:  # packet_loss_percent
                                val = max(0.0, min(1.2, base_loss + abs(random.gauss(0, 0.15))))

                        val = round(float(val), 2)
                        cur.execute(
                            "INSERT INTO monitoring_metric(device_id, metric_type, metric_value, recorded_at) VALUES (%s,%s,%s,%s) RETURNING metric_id",
                            (device_id, metric_type, val, recorded_at),
                        )
                        metric_id = cur.fetchone()[0]

                        # Label every reading (anomaly or not) so the AI screen can be evaluated honestly.
                        ground_truth_records.append({
                            "metric_id": metric_id,
                            "device_id": device_id,
                            "metric_type": metric_type,
                            "metric_value": val,
                            "is_anomaly": int(kind != "normal"),
                            "kind": kind,
                            "reason": reason,
                        })

            # 8. Group related trigger-raised alerts into 4 incidents and resolve 2 of them.
            # Find each alert by the device and metric type of the reading that raised it.
            cur.execute(
                "SELECT a.alert_id, d.device_name, m.metric_type, a.created_at "
                "FROM alert a JOIN monitoring_metric m USING (metric_id) JOIN network_device d USING (device_id) "
                "ORDER BY a.alert_id"
            )
            all_alerts = cur.fetchall()
            print(f"Trigger-generated alerts count: {len(all_alerts)}")
            alert_by_source = {(dev, mtype): (alert_id, created) for alert_id, dev, mtype, created in all_alerts}

            # (description, priority, status, hours to resolve or None, related alerts as (device, metric type)).
            # 12 of the alerts are grouped; the rest stay unassigned for Query 8.
            incident_plan = [
                ("Core router CPU and memory saturation", "CRITICAL", "IN_PROGRESS", 4,
                 [("core-rtr-01", "cpu_percent"), ("core-rtr-01", "memory_percent"), ("core-rtr-02", "cpu_percent")]),
                ("Core-to-edge path: core-rtr-02 latency and fw-edge-01 overload", "HIGH", "IN_PROGRESS", 6,
                 [("core-rtr-02", "latency_ms"), ("fw-edge-01", "cpu_percent"), ("fw-edge-01", "packet_loss_percent")]),
                ("Memory pressure on fw-edge-02 and dist-sw-01", "MEDIUM", "OPEN", None,
                 [("fw-edge-02", "memory_percent"), ("dist-sw-01", "memory_percent"), ("dist-sw-01", "cpu_percent")]),
                ("Distribution layer: dist-sw-03 overload and dist-sw-02 latency", "HIGH", "IN_PROGRESS", None,
                 [("dist-sw-03", "cpu_percent"), ("dist-sw-03", "packet_loss_percent"), ("dist-sw-02", "latency_ms")]),
            ]

            for desc, prio, status, hours_to_resolve, sources in incident_plan:
                group = [alert_by_source[source] for source in sources]
                # The engineer opens the incident 15 minutes after the newest alert in the group.
                opened_at = max(created for _, created in group) + timedelta(minutes=15)
                # Create the incident and attach its alerts in the same transaction, so it is never empty.
                cur.execute(
                    "INSERT INTO incident(description, priority, incident_status, opened_at) VALUES (%s,%s,%s,%s) RETURNING incident_id",
                    (desc, prio, status, opened_at),
                )
                inc_id = cur.fetchone()[0]
                cur.execute(
                    "UPDATE alert SET incident_id = %s WHERE alert_id = ANY(%s)",
                    (inc_id, [alert_id for alert_id, _ in group]),
                )
                if hours_to_resolve:
                    # Resolve with an explicit resolved_at so resolution times are realistic;
                    # trg_incident_resolved then marks the incident's alerts RESOLVED.
                    cur.execute(
                        "UPDATE incident SET incident_status = 'RESOLVED', resolved_at = %s WHERE incident_id = %s",
                        (opened_at + timedelta(hours=hours_to_resolve), inc_id),
                    )

            # 9. Verify the Audit Ledger chain
            cur.execute("SELECT is_valid, first_broken_id, rows_checked FROM fn_verify_audit_chain()")
            chain_status = cur.fetchone()
            print(f"Audit ledger verification: valid={chain_status[0]}, broken_id={chain_status[1]}, rows_checked={chain_status[2]}")

            # 10. Write ground_truth.csv
            gt_path = ROOT / "db/ground_truth.csv"
            with open(gt_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=["metric_id", "device_id", "metric_type", "metric_value", "is_anomaly", "kind", "reason"])
                writer.writeheader()
                writer.writerows(ground_truth_records)
            anomalies = sum(r["is_anomaly"] for r in ground_truth_records)
            print(f"Ground truth written: {len(ground_truth_records)} labelled readings, {anomalies} anomalies -> {gt_path}")

            # 11. Print row counts
            tables = [
                "network_device",
                "device_interface",
                "ip_address",
                "network_link",
                "vlan",
                "link_vlan",
                "monitoring_metric",
                "alert",
                "incident",
                "audit_log",
            ]
            row_counts = {}
            for tbl in tables:
                # Table names cannot be bound parameters, so quote them as identifiers instead of formatting a string.
                cur.execute(pgsql.SQL("SELECT COUNT(*) FROM {}").format(pgsql.Identifier(tbl)))
                cnt = cur.fetchone()[0]
                row_counts[tbl] = cnt
                print(f"  {tbl}: {cnt}")

    return row_counts


if __name__ == "__main__":
    seed_database()
