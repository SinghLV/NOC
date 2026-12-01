# Network Operations Centre (NOC) Monitoring and Incident Management System

RV College of Engineering, Bengaluru · Department of Computer Science and Engineering · Database Management Systems (CD252IA) mini-project

| USN | Name |
|---|---|
| 1RV24CS141 | Lakshyavijay Singh Shekhawat |
| 1RV24CS134 | Kothapalli Pranav Tejas |
| 1RV24CS144 | Maharshi Manas Kashyap |

A Network Operations Centre watches a network around the clock. This project models what it tracks in one normalised PostgreSQL database: network devices with their interfaces and IP addresses, links between devices and the VLANs they carry, monitoring metrics for each device, alerts raised from those readings, and incidents opened to resolve them. A thin Streamlit app on top makes the database easy to demonstrate.

The whole chain is traceable through foreign keys: **device → monitoring metric → alert → incident**, and **device → interface → IP address**.

## Why a database

NOC data is usually spread across an inventory spreadsheet, a monitoring tool, alert emails and a ticketing system. That causes:
- **Data silos:** an alert cannot be traced back to its reading, device, interface and IP.
- **Repeated data:** device and VLAN details are copied into many sheets.
- **Weak integrity:** nothing stops a duplicate MAC address or an alert with no source reading.
- **Lists in one cell:** the VLANs on a link cannot be queried one at a time.
- **No grouping:** one fault produces many separate tickets.
- **Manual times:** resolution time is unreliable.

Here every fact is stored once, constraints reject bad data, related alerts are grouped under one incident, and reports are computed from stored records.

## How to run

You need PostgreSQL 15 or 16 and Python 3.11. `requirements.txt` pins the exact package versions the app and tests were verified with.

### Option A: Docker

```bash
docker compose up -d
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python db/seed.py
streamlit run app.py
```

### Option B: PostgreSQL installed locally

Create the user and the two databases once. The user needs to create roles, because the seed creates the read-only `noc_readonly` login; a superuser is simplest for a local classroom database, and Docker's user is one too.

```bash
psql -d postgres -c "CREATE ROLE noc_user LOGIN SUPERUSER PASSWORD 'noc_password';"
createdb -O noc_user noc_db
createdb -O noc_user noc_test_db
```

Then run the same Python steps as in Option A, from `python3.11 -m venv .venv` onwards.

On macOS with Homebrew, if PostgreSQL fails to start with "postmaster became multithreaded during startup", start it with a locale set:

```bash
LC_ALL=en_US.UTF-8 pg_ctl -D /opt/homebrew/var/postgresql@15 start
```

### Open the app

Streamlit prints the address; it is normally http://localhost:8501. Pick a screen from the sidebar.

`python db/seed.py` creates the schema if it is missing, resets all demo data and prints the row counts. Run it again whenever you want a clean demo.

### Before a demo

1. Make sure PostgreSQL is running.
2. Run `python db/seed.py` on the day. Sample readings are generated for the 48 hours before seeding, so the Dashboard and Metrics charts and the "no reading in the last 6 hours" report need a recent seed.
3. Start the app with `streamlit run app.py`. If it was already running when the code changed, stop it with Ctrl+C and start it again.
4. Run `pytest` once to confirm everything passes.

## Synopsis checklist

| Synopsis | Where it is in the prototype |
|---|---|
| One normalised database of nine relations | `db/schema.sql` |
| Traceable pipeline device → metric → alert → incident | Foreign keys; Query 10 traces an incident to its devices; Incidents screen |
| ER diagram with 8 relationships, ER-to-relational mapping, normalisation to 3NF | Design and Constraints screen; [Database design](#database-design) below |
| PRIMARY KEY, FOREIGN KEY, NOT NULL, UNIQUE (`mac_address`, `vlan_number`), composite key on the junction table, tested with wrong inserts | `db/schema.sql`; eight rolled-back demos on the Design and Constraints screen; `tests/test_constraints.py` |
| Network roles: a link's source and target are two foreign keys | `network_link`; Devices screen shows each link with the device's role |
| Alert grouping: many alerts per incident, an alert may have no incident | Alerts screen groups alerts into a new or existing incident in one transaction |
| Reports with joins, GROUP BY, aggregates and views | `db/queries.sql` (Queries 1–10); Reports screen; views `v_open_incidents`, `v_device_alert_counts`, `v_incident_resolution_time` |
| Devices with the most alerts, open incidents by priority, time to resolve | Queries 2, 3 and 4; Dashboard |
| Sample data from a small script | `db/seed.py` |
| Technology trends: dashboards and anomaly detection on the stored metric history | Dashboard, Analytics Studio, AI Insights |
| Out of scope: live SNMP collection and automatic configuration | Not built |

## Database design

### Relations

| Relation | Attributes (primary key first) | Notes |
|---|---|---|
| `network_device` | device_id, device_name, device_type, management_ip, status | |
| `device_interface` | interface_id, device_id FK, interface_name, mac_address, status | `mac_address` UNIQUE |
| `ip_address` | ip_id, interface_id FK, ip_address, subnet_mask | one IP per row |
| `network_link` | link_id, source_device_id FK, target_device_id FK, bandwidth, link_status | source ≠ target |
| `vlan` | vlan_id, vlan_name, vlan_number | `vlan_number` UNIQUE, 1–4094 |
| `link_vlan` | (link_id FK, vlan_id FK) | junction table for CARRIES, composite key |
| `monitoring_metric` | metric_id, device_id FK, metric_type, metric_value, recorded_at | |
| `alert` | alert_id, metric_id FK, incident_id FK, severity, message, alert_status, created_at | `incident_id` nullable |
| `incident` | incident_id, description, priority, incident_status, opened_at, resolved_at | resolved_at ≥ opened_at |

### ER relationships

Eight entities and eight relationships. SOURCE OF and TARGET OF are two relationships between the same entities because a device plays two roles on a link. Where participation is total, the foreign key is NOT NULL.

| Relationship | Entities | Cardinality | Participation |
|---|---|---|---|
| HAS INTERFACE | network_device : device_interface | 1 : N | interface total |
| HAS IP ADDRESS | device_interface : ip_address | 1 : N | IP total |
| SOURCE OF | network_device : network_link | 1 : N | link total |
| TARGET OF | network_device : network_link | 1 : N | link total |
| CARRIES | network_link : vlan | M : N via `link_vlan` | partial |
| HAS METRIC | network_device : monitoring_metric | 1 : N | metric total |
| GENERATES | monitoring_metric : alert | 1 : N | alert total |
| CREATES | incident : alert | 1 : N | incident total, alert partial (nullable FK) |

### ER-to-relational mapping

- **Step 1, strong entities:** eight relations.
- **Step 4, 1:N relationships:** seven foreign keys on the N side: `device_interface.device_id`, `ip_address.interface_id`, `network_link.source_device_id`, `network_link.target_device_id`, `monitoring_metric.device_id`, `alert.metric_id`, `alert.incident_id`.
- **Step 5, M:N relationships:** one new relation, `link_vlan`.
- **Steps 2, 3, 6 and 7:** there are no weak entities, 1:1 relationships, multivalued attributes or n-ary relationships.

### Normalisation

- **1NF:** a `device_interface` relation with a nested list of IP addresses is not atomic. It is split so that `ip_address` is its own relation with one IP per row.
- **2NF:** a combined link-and-VLAN relation keyed by (link_id, vlan_id) has partial dependencies `link_id → bandwidth` and `vlan_id → vlan_name`. It is split into `network_link`, `vlan` and `link_vlan`.
- **3NF:** a combined alert relation has transitive dependencies `alert_id → metric_id → metric details` and `alert_id → incident_id → incident details`. It is split into `alert`, `monitoring_metric` and `incident`.

In the final relations every non-key attribute depends on the key, the whole key and nothing but the key. Resolution time is derived from `opened_at` and `resolved_at` in a view, never stored.

### Constraints, triggers, views and indexes

- **Constraints:** PRIMARY KEY on every relation, a composite key on `link_vlan`, FOREIGN KEY for every relationship, NOT NULL where participation is total, UNIQUE on `mac_address` and `vlan_number`. CHECK constraints limit status, priority and severity to their allowed values, keep a link's endpoints different, keep VLAN numbers in 1–4094 and keep `resolved_at` after `opened_at`.
- **Deleting a parent that still has children is refused.** The app shows a plain message and the exact PostgreSQL error.
- **Triggers** (beyond the synopsis):
  - `trg_metric_raises_alert` inserts an OPEN alert when a reading crosses a threshold: CPU ≥ 80/90 %, memory ≥ 85/95 %, latency ≥ 100/250 ms, packet loss ≥ 2/5 % (warning/critical). Bandwidth never alerts.
  - `trg_incident_resolved` stamps `resolved_at` when an incident becomes RESOLVED and resolves its alerts.
- **Views:** `v_open_incidents`, `v_device_alert_counts`, `v_incident_resolution_time`.
- **Indexes:** on the foreign keys of interfaces, IP addresses, links and alerts; (device_id, recorded_at DESC) for latest-reading lookups; and a partial index on open alerts.
- **An incident must have at least one alert.** This cannot be a plain constraint because the foreign key is on the alert side, so the app creates the incident and attaches its alerts in one transaction.

## Sample data

`db/seed.py` builds the same data every time (`random.seed(42)`) in one transaction:
- 12 devices: 2 core routers, 2 firewalls, 4 distribution switches and 4 access switches. One is DOWN, one DEGRADED and one in MAINTENANCE.
- 30 interfaces and 42 IP addresses.
- 14 links and 6 VLANs, with 22 link-VLAN rows.
- 600 metric readings over 48 hours, including deliberate spikes.

The seed never inserts alerts directly. The trigger raises all 17 alerts from the readings. The seed then groups 12 of them into 4 incidents (2 resolved) and leaves 5 unassigned. It also writes `db/ground_truth.csv`, which labels each reading for AI Insights.

## Reports

`db/queries.sql` holds the named queries, each with a plain-English explanation and its relational algebra. The Reports screen reads this file, so the SQL shown in the app is exactly the SQL in the file.

| # | Report | Technique |
|---|---|---|
| 1 | Links with source and target device names | network_device joined twice |
| 2 | Devices ranked by number of alerts | view + RANK() |
| 3 | Open incidents by priority with alert counts | view + GROUP BY |
| 4 | Average and maximum resolution time per priority | view + aggregates |
| 5 | Interfaces with no IP address | LEFT JOIN … IS NULL |
| 6 | Links per VLAN, including unused VLANs | LEFT JOIN + COUNT |
| 7 | Latest reading per device and metric type | ROW_NUMBER() OVER (PARTITION BY …), with EXPLAIN ANALYZE; 7b shows the index in use |
| 8 | Alerts not linked to any incident | IS NULL filter |
| 9 | Devices with no reading in the last 6 hours | NOT EXISTS subquery |
| 10 | Full trace of one incident to its devices | 4-table join |

Queries 11 and 12 serve the AI Insights and Audit Ledger add-ons.

## Screens

**Core:**
- **Dashboard:** device status, open alerts by severity, open incidents, average resolution time, alerts over time, top devices, latest CPU.
- **Devices:** search, add, edit and delete; each device's interfaces, IPs, links (as source and as target), metrics and alerts.
- **Interfaces and IPs:** add interfaces and several IPs per interface (1NF).
- **Links and VLANs:** create links, assign and remove VLANs (M:N junction), topology graph coloured by status.
- **Metrics:** record a reading (fires the alert trigger) and chart readings.
- **Alerts:** filter, acknowledge, and group alerts into a new or existing incident in one transaction.
- **Incidents:** change status, see attached alerts and the derived resolution time.
- **Reports (SQL Explorer):** the ten named queries.
- **Design and Constraints demo:** the ER relationships, mapping and normalisation from the synopsis, and eight invalid operations, each run in a rolled-back transaction.

**Add-ons**, beyond the synopsis. They read the nine core tables and write only to their own tables in `db/extensions.sql`, which the seed runs. The nine core relations stay exactly as designed.
- **Analytics Studio:** six preset charts and a chart switcher with 14 chart types over ten SQL datasets, each with its SQL visible.
- **Query Builder and SQL Console:**
  - The builder composes safe SQL from allowlisted table and column names with bound values.
  - The console is read-only: it logs in as `noc_readonly` in a READ ONLY transaction with a 5 s timeout.
  - Sandbox mode runs INSERT, UPDATE and DELETE so you can see triggers fire, then always rolls back.
- **Report Center:** a NOC status report, an incident report or any named query, as PDF, Excel, CSV or HTML, each section with its SQL.
- **AI Insights:** z-score and Isolation Forest anomaly detection, scored against the labels in `db/ground_truth.csv`. Thresholds catch 17 of the 25 labelled anomalies and none of the 8 subtle ones. Both models catch all 25, with 1 and 5 false alarms. The screen also states the caveats.
- **Audit Ledger:** a hash-chained, append-only log of incident and alert changes, like blocks in a blockchain. It is checked by PostgreSQL and independently in Python, and a tamper demo shows edits and deletions being detected (always rolled back).
- **3D Topology:** a rotatable view of devices and links, layered by network tier.

## Suggested viva demo

1. **Design and Constraints demo:** walk through the relationships, mapping and normalisation, then try duplicate MAC, link with identical endpoints and delete device with interfaces.
2. **Devices:** open core-rtr-01 to show device → interface → IP, and its links as source and as target.
3. **Links and VLANs:** the topology and the M:N VLAN assignment.
4. **Metrics:** record `cpu_percent` 95 for a device. On **Alerts** a new CRITICAL alert appears, raised by the trigger.
5. **Alerts:** select that alert and another, and create an incident.
6. **Incidents:** set it to RESOLVED. `resolved_at` is stamped, its alerts become RESOLVED and the resolution time is derived.
7. **Reports:** Queries 2, 3 and 4 (the synopsis's reports), Query 10's full trace, and Query 7's EXPLAIN ANALYZE.
8. **Add-ons, if time allows:** AI Insights, the Audit Ledger tamper demo, Analytics Studio.

Steps 4–6 change the demo data; run `python db/seed.py` afterwards to reset it.

## Tests

```bash
pytest
```

`pytest` reads `TEST_DATABASE_URL` from `.env` and refuses to run against the demo database. Every test runs in a transaction that is rolled back. Load the test database once first:

```bash
DATABASE_URL=postgresql://noc_user:noc_password@localhost:5432/noc_test_db python db/seed.py
```

With Docker (Option A), create that database first:

```bash
docker compose exec postgres createdb -U noc_user noc_test_db
```

The 109 tests cover:
- **Core:** every business rule and a valid insert, every trigger threshold (warning, critical and just below), resolution stamping, the derived resolution time, all ten reports and the index used by the latest-reading lookup.
- **Add-ons:** the console's read-only guard, the query builder's SQL and its injection checks, the sandbox rollback, every chart type and export format, the anomaly detectors, and the ledger's append-only guard and tamper detection.

## Project structure

```text
app.py                  Streamlit entry point and sidebar
db/schema.sql           the nine relations, indexes, triggers and views
db/extensions.sql       add-on tables: audit ledger, anomaly scores, saved queries, read-only role
db/seed.py              deterministic sample data
db/queries.sql          named report queries
db/ground_truth.csv     anomaly labels written by the seed
modules/data_access.py  all application SQL
modules/*.py            one module per screen, plus helpers (charts, sql_guard, anomaly, ledger, report_export)
tests/                  pytest suite
docker-compose.yml      PostgreSQL 16 for Option A
```

The passwords in `docker-compose.yml`, `.env.example` and `db/extensions.sql` are local development values for this classroom prototype; change them before exposing the database beyond your machine.

## Out of scope

Live data collection from real devices (SNMP), automatic device configuration, user login and cloud deployment.
