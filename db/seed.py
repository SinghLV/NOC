"""Load deterministic demonstration data; every alert is produced by the DB trigger."""
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
DEVICES = [
    ("core-rtr-01", "Router", "10.0.0.1", "UP"), ("core-rtr-02", "Router", "10.0.0.2", "UP"),
    ("fw-edge-01", "Firewall", "10.0.0.3", "UP"), ("fw-edge-02", "Firewall", "10.0.0.4", "DEGRADED"),
    ("dist-sw-01", "Distribution Switch", "10.0.1.1", "UP"), ("dist-sw-02", "Distribution Switch", "10.0.1.2", "UP"),
    ("dist-sw-03", "Distribution Switch", "10.0.1.3", "DOWN"), ("dist-sw-04", "Distribution Switch", "10.0.1.4", "UP"),
    ("access-sw-01", "Access Switch", "10.0.2.1", "UP"), ("access-sw-02", "Access Switch", "10.0.2.2", "UP"),
    ("access-sw-03", "Access Switch", "10.0.2.3", "MAINTENANCE"), ("access-sw-04", "Access Switch", "10.0.2.4", "UP"),
]
VLANS = [("users", 10), ("voice", 20), ("servers", 30), ("guest", 40), ("cameras", 50), ("management", 99)]


def main():
    random.seed(42)
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL is required. Copy .env.example to .env and export it.")
    with psycopg2.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.network_device')")
            if cur.fetchone()[0] is None:
                cur.execute((ROOT / "db/schema.sql").read_text())
            # Clear child tables before parents and reset identity sequences for repeatable IDs.
            cur.execute("TRUNCATE alert, link_vlan, ip_address, monitoring_metric, incident, device_interface, network_link, vlan, network_device RESTART IDENTITY CASCADE")
            for name, kind, ip, status in DEVICES:
                cur.execute("INSERT INTO network_device(device_name,device_type,management_ip,status) VALUES (%s,%s,%s,%s)", (name, kind, ip, status))
            # Create thirty interfaces with deterministic unique MAC addresses.
            for d in range(1, 13):
                for port in range(1, 3 if d <= 6 else 4):
                    mac = f"02:00:{d:02x}:{port:02x}:00:{d+port:02x}"
                    cur.execute("INSERT INTO device_interface(device_id,interface_name,mac_address,status) VALUES (%s,%s,%s,%s) RETURNING interface_id", (d, f"Gi0/{port}", mac, "DOWN" if d == 7 and port == 1 else "UP"))
                    interface_id = cur.fetchone()[0]
                    # Most interfaces get one IP; selected interfaces get a second or third row.
                    count = 3 if (d, port) in {(1, 1), (2, 1), (5, 1)} else 2 if (d + port) % 4 == 0 else 1
                    for n in range(count):
                        cur.execute("INSERT INTO ip_address(interface_id,ip_address,subnet_mask) VALUES (%s,%s,%s)", (interface_id, f"10.{d}.{port}.{n+10}", "255.255.255.0"))
            edges = [(1,3),(2,4),(1,2),(3,5),(3,6),(4,7),(4,8),(5,6),(5,9),(6,10),(6,11),(8,12),(7,8),(2,3)]
            for idx, (src, dst) in enumerate(edges):
                cur.execute("INSERT INTO network_link(source_device_id,target_device_id,bandwidth,link_status) VALUES (%s,%s,%s,%s)", (src,dst,random.choice([100,1000,10000]), "DEGRADED" if idx == 6 else "DOWN" if idx == 12 else "UP"))
            for name, number in VLANS:
                cur.execute("INSERT INTO vlan(vlan_name,vlan_number) VALUES (%s,%s)", (name,number))
            # Assign 24 VLAN-on-link pairs, allowing multiple VLANs per link.
            pairs = [(link, vlan) for link in range(1, 15) for vlan in range(1, 7) if (link * 3 + vlan * 5) % 4 != 0][:24]
            for link, vlan in pairs:
                cur.execute("INSERT INTO link_vlan(link_id,vlan_id) VALUES (%s,%s)", (link,vlan))
            # Five metric families per device, ten samples per family in the prior 48 hours.
            metric_types = ["cpu_percent", "memory_percent", "bandwidth_mbps", "latency_ms", "packet_loss_percent"]
            now = datetime.now(timezone.utc)
            for device in range(1, 13):
                for metric_type in metric_types:
                    for sample in range(10):
                        if metric_type == "cpu_percent": value = random.uniform(20, 65)
                        elif metric_type == "memory_percent": value = random.uniform(35, 78)
                        elif metric_type == "bandwidth_mbps": value = random.uniform(20, 900)
                        elif metric_type == "latency_ms": value = random.uniform(5, 60)
                        else: value = random.uniform(0, 1)
                        # A few deliberate spikes exercise the threshold trigger.
                        if sample == 9 and (device, metric_type) in {(1,"cpu_percent"),(2,"cpu_percent"),(3,"cpu_percent"),(5,"cpu_percent"),(8,"cpu_percent"),(9,"cpu_percent"),(11,"cpu_percent"),(4,"memory_percent"),(12,"memory_percent"),(1,"memory_percent"),(5,"memory_percent"),(7,"memory_percent"),(6,"latency_ms"),(10,"latency_ms"),(2,"latency_ms"),(7,"packet_loss_percent"),(3,"packet_loss_percent"),(9,"packet_loss_percent"),(12,"packet_loss_percent")}:
                            value = {"cpu_percent": random.choice([82, 93]), "memory_percent": 97, "latency_ms": 275, "packet_loss_percent": 6}[metric_type]
                        recorded = now - timedelta(hours=random.uniform(0,48))
                        cur.execute("INSERT INTO monitoring_metric(device_id,metric_type,metric_value,recorded_at) VALUES (%s,%s,%s,%s)", (device,metric_type,round(value,2),recorded))
            # Group selected trigger-created alerts and resolve two incidents at realistic times.
            cur.execute("SELECT alert_id FROM alert ORDER BY alert_id LIMIT 16")
            alert_ids = [row[0] for row in cur.fetchall()]
            groups = [alert_ids[i:i+3] for i in range(0, min(15,len(alert_ids)), 3)]
            for idx, group in enumerate(groups):
                opened = now - timedelta(hours=28-idx*3)
                cur.execute("INSERT INTO incident(description,priority,incident_status,opened_at) VALUES (%s,%s,%s,%s) RETURNING incident_id", (f"Seed incident {idx+1}: correlated threshold alerts", ["CRITICAL","HIGH","MEDIUM","LOW","HIGH"][idx], "RESOLVED" if idx < 2 else "IN_PROGRESS", opened))
                incident_id = cur.fetchone()[0]
                for alert_id in group:
                    cur.execute("UPDATE alert SET incident_id=%s WHERE alert_id=%s", (incident_id,alert_id))
                if idx < 2:
                    cur.execute("UPDATE incident SET incident_status='RESOLVED',resolved_at=%s WHERE incident_id=%s", (opened+timedelta(minutes=37+idx*24),incident_id))
        with conn.cursor() as cur:
            # Print counts using explicit SQL so no identifiers are interpolated into statements.
            counts = [
                ("network_device", "SELECT COUNT(*) FROM network_device"),
                ("device_interface", "SELECT COUNT(*) FROM device_interface"),
                ("ip_address", "SELECT COUNT(*) FROM ip_address"),
                ("network_link", "SELECT COUNT(*) FROM network_link"),
                ("vlan", "SELECT COUNT(*) FROM vlan"),
                ("link_vlan", "SELECT COUNT(*) FROM link_vlan"),
                ("monitoring_metric", "SELECT COUNT(*) FROM monitoring_metric"),
                ("alert", "SELECT COUNT(*) FROM alert"),
                ("incident", "SELECT COUNT(*) FROM incident"),
            ]
            for table, statement in counts:
                cur.execute(statement)
                print(f"{table}: {cur.fetchone()[0]}")


if __name__ == "__main__":
    main()
