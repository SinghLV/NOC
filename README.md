# Network Operations Centre (NOC) Monitoring and Incident Management System

A Network Operations Centre monitors a company's network 24/7. This project is the database behind one, built for a large enterprise network, with a web console on top. The database answers four questions:

1. **What devices are present?** Routers, firewalls and switches, their interfaces and IP addresses.
2. **How are they connected?** Links between devices and the VLANs each link carries.
3. **How are they performing?** Timestamped readings: CPU, memory, bandwidth, latency and packet loss.
4. **When a problem occurs, what alert was raised and who is handling it?** Alerts raised from readings, grouped into incidents that are worked on and resolved.

Everything is traceable through foreign keys: **device → metric reading → alert → incident**, and **device → interface → IP address**.

The design is relational first: one normalised PostgreSQL database of nine relations in 3NF, with constraints, triggers and views doing the work. The Streamlit app is a thin console that makes the database easy to explore and demonstrate.

## Contents

- [What it does](#what-it-does)
- [Database design](#database-design)
- [Requirements](#requirements)
- [Run on macOS](#run-on-macos) · [Run on Windows](#run-on-windows) · [Run with Docker](#run-with-docker-macos-windows-or-linux)
- [Using the app](#using-the-app)
- [Run the tests](#run-the-tests)
- [Configuration](#configuration)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)

## What it does

**Monitoring and incident management**
- Records devices, interfaces, IP addresses, links, VLANs and readings, with constraints that reject bad data (duplicate MAC, a link from a device to itself, an alert without a reading, deleting a device that still has interfaces, and more).
- A reading over a threshold raises an alert automatically, inside PostgreSQL.
- Related alerts are grouped into an incident in one transaction. Resolving the incident stamps its time and resolves its alerts.
- Ten named SQL reports answer the NOC's everyday questions, each shown with a plain-English explanation and its live result.

**Behaves like a live NOC**
- **Live telemetry:** a **Live** switch streams simulated readings every 5 seconds. PostgreSQL raises the alerts, a pop-up announces each one, and the Dashboard redraws itself like a NOC wall screen. Devices that are DOWN or in maintenance send nothing. Real collection from devices (SNMP) is out of scope, so the readings are simulated.
- **Device status follows its alerts:** a critical alert marks a device DEGRADED, and resolving its last critical alert brings it back UP.
- **Response-time targets (SLA):** each severity has a time within which an alert must be acknowledged: critical 15 minutes, warning 60 minutes, info 4 hours. Alerts that miss it are listed as SLA breaches until someone acknowledges them.

**Console**
- **Dashboard:**
  - The four questions above, each with a link to the screen that answers it.
  - A status line, a network-health ring, and tiles for open alerts, open incidents, MTTR (mean time to resolve) and SLA breaches.
  - The incident lifecycle (open → in progress → resolved → closed), alert activity, a live alert feed, CPU per device against its thresholds, the noisiest devices and open incidents.
- **Status bar on every screen:** the app's name, signed-in user menu (change password / sign out), the **Live** (operators only) and **Light / Dark** switches and a refresh button.
- **Role-based sign-in:** two roles (`OPERATOR` and `MANAGER`) backed by salted PBKDF2-SHA256 password hashes in `app_user`, lockout after 5 failed attempts (15 minutes), 30-minute idle timeout, and audit rows in `login_event`. Managers connect read-only via `noc_readonly` so PostgreSQL itself refuses writes.
- **Screens**, grouped in the top menu:

| Menu | Screens | Role |
|---|---|---|
| Monitor | Dashboard, Devices, Interfaces & IPs, Links & VLANs (with a topology graph), Metrics | Both (Interfaces, Links & Metrics edit screens: Operator) |
| Operations | Alerts (clickable Severity/Status pie charts & Device bar chart with chips to filter, acknowledge, group into incidents, SLA breaches), Incidents (ownership & lifecycle) | Both |
| Analysis | **Analysis by time period** (trends, top devices, models/vendors & IT operators, resources crossing thresholds + heatmap, Dynamic Query with live SQL & CSV export), **Reports** (Time-period report, NOC status report, Incident report, Single named query — export as PDF, Excel, CSV/ZIP or HTML) | Manager |
| Insights | **Ask the NOC** (local rule-based NLP-to-SQL query interface with entity extraction, live SQL preview, charts & CSV export; strictly read-only), AI Insights (z-score and Isolation Forest anomaly detection), Audit Ledger (hash-chained, tamper-evident) | Both / Manager |
| Database *(built, held back in `app.py`)* | Named queries (with EXPLAIN ANALYZE for Query 7), Analytics Studio (14 chart types), Query tools (Query Builder, read-only SQL Console, Sandbox), 3D Topology | — |

## Database design

### Relations

Nine relations in 3NF, in `db/schema.sql`:

| Relation | Attributes (primary key first) |
|---|---|
| `network_device` | device_id, device_name, device_type, management_ip, status |
| `device_interface` | interface_id, device_id → network_device, interface_name, mac_address (unique), status |
| `ip_address` | ip_id, interface_id → device_interface, ip_address, subnet_mask |
| `network_link` | link_id, source_device_id → network_device, target_device_id → network_device, bandwidth, link_status |
| `vlan` | vlan_id, vlan_name, vlan_number (unique, 1–4094) |
| `link_vlan` | (link_id → network_link, vlan_id → vlan), the junction table for CARRIES |
| `monitoring_metric` | metric_id, device_id → network_device, metric_type, metric_value, recorded_at |
| `alert` | alert_id, metric_id → monitoring_metric, incident_id → incident (nullable), severity, message, alert_status, created_at |
| `incident` | incident_id, description, priority, incident_status, opened_at, resolved_at |

### ER relationships

Eight entities, all strong (each has its own primary key), and eight relationships. SOURCE OF and TARGET OF are separate because a device plays two roles on a link. Total participation is a NOT NULL foreign key.

| Relationship | Entities | Cardinality | Participation |
|---|---|---|---|
| HAS INTERFACE | network_device : device_interface | 1 : N | every interface belongs to a device |
| HAS IP ADDRESS | device_interface : ip_address | 1 : N | every IP belongs to an interface |
| SOURCE OF | network_device : network_link | 1 : N | every link has a source device |
| TARGET OF | network_device : network_link | 1 : N | every link has a target device |
| CARRIES | network_link : vlan | M : N via `link_vlan` | partial on both sides |
| HAS METRIC | network_device : monitoring_metric | 1 : N | every reading belongs to a device |
| GENERATES | monitoring_metric : alert | 1 : N | every alert comes from a reading |
| CREATES | incident : alert | 1 : N | every incident has an alert; an alert may have no incident |

**ER-to-relational mapping:** step 1 gives eight relations from the strong entities, step 4 adds seven foreign keys for the 1:N relationships, and step 5 adds `link_vlan` for the M:N relationship. There are no weak entities, 1:1 relationships, multivalued attributes or n-ary relationships.

### Normalisation

- **1NF:** an interface with a nested list of IP addresses is split so that `ip_address` holds one IP per row.
- **2NF:** a combined link-and-VLAN relation has partial dependencies (`link_id → bandwidth`, `vlan_id → vlan_name`), so it is split into `network_link`, `vlan` and `link_vlan`.
- **3NF:** a combined alert relation has transitive dependencies (`alert_id → metric_id → metric details`, `alert_id → incident_id → incident details`), so it is split into `alert`, `monitoring_metric` and `incident`.

Resolution time is derived from `opened_at` and `resolved_at` in a view, never stored.

### Constraints

- PRIMARY KEY on every relation, with a composite key on `link_vlan`.
- FOREIGN KEY for every relationship, NOT NULL where participation is total.
- UNIQUE on `mac_address` and `vlan_number`.
- CHECK constraints for:
  - allowed status, priority and severity values
  - a link's two ends being different devices
  - VLAN numbers in 1–4094
  - `resolved_at` not being before `opened_at`
- Deleting a parent that still has children is refused; the app shows a plain message and the exact PostgreSQL error.

"Every incident has at least one alert" cannot be a column constraint because the foreign key is on the alert side. The app creates the incident and attaches its alerts in one transaction, and rolls back if any alert is already taken.

### Triggers and views

| Object | What it does | File |
|---|---|---|
| `trg_metric_raises_alert` | A reading over a threshold inserts an OPEN alert: CPU ≥ 80 / 90 %, memory ≥ 85 / 95 %, latency ≥ 100 / 250 ms, packet loss ≥ 2 / 5 % (warning / critical). Bandwidth never alerts. | schema.sql |
| `trg_incident_resolved` | When an incident becomes RESOLVED, stamps `resolved_at` and resolves its alerts. | schema.sql |
| `trg_alert_degrades_device` | A critical alert marks its device DEGRADED (DOWN and MAINTENANCE devices keep their status). | extensions.sql |
| `trg_alert_recovers_device` | Resolving a device's last critical alert brings a DEGRADED device back UP. | extensions.sql |
| Audit triggers | Append a hash-chained row to `audit_log` for every incident and alert change, and refuse UPDATE, DELETE and TRUNCATE on the log. | extensions.sql |
| `v_open_incidents` | Open and in-progress incidents with their alert counts. | schema.sql |
| `v_device_alert_counts` | Alerts per device, through its readings. | schema.sql |
| `v_incident_resolution_time` | Resolution time of each resolved incident. | schema.sql |
| `v_sla_breaches` | Open alerts past their target in `alert_sla`. | extensions.sql |

The nine core relations and their two triggers are exactly as designed. Everything added for the NOC behaviour and the add-on screens lives in `db/extensions.sql`: the `audit_log`, `anomaly_score`, `saved_query` and `alert_sla` tables, the extra triggers and views, and a read-only `noc_readonly` login for the SQL console.

### Indexes

- Indexes on the foreign keys of interfaces, IP addresses, links and alerts.
- (device_id, recorded_at DESC) for latest-reading lookups.
- A partial index on open alerts.

### Named reports

`db/queries.sql` holds the queries, each with a plain-English explanation and its relational algebra. The Reports screen runs the queries straight from this file and shows each one's explanation and live result; the SQL itself is presented from the file.

| # | Report | Technique |
|---|---|---|
| 1 | Links with source and target device names | network_device joined twice |
| 2 | Devices ranked by number of alerts | view + RANK() |
| 3 | Open incidents by priority with alert counts | view + GROUP BY |
| 4 | Average and maximum resolution time per priority | view + aggregates |
| 5 | Interfaces with no IP address | LEFT JOIN … IS NULL |
| 6 | Links per VLAN, including unused VLANs | LEFT JOIN + COUNT |
| 7 | Latest reading per device and metric type | ROW_NUMBER() OVER (PARTITION BY …); 7b shows the index in use |
| 8 | Alerts not linked to any incident | IS NULL filter |
| 9 | Devices with no reading in the last 6 hours | NOT EXISTS subquery |
| 10 | Full trace of one incident to its devices | 4-table join |
| 11 | Anomalies the thresholds missed | view (AI Insights) |
| 12 | Audit trail of one incident | hash-chained ledger |
| 13 | Alerts past their response-time target | view + configuration table |

### Sample data

`python db/seed.py` builds the same network every time (`random.seed(42)`):
- **Devices:** 12 (2 core routers, 2 firewalls, 4 distribution switches, 4 access switches), with 30 interfaces and 42 IP addresses.
- **Topology:** 14 links and 6 VLANs.
- **Readings:** 600 across the last 48 hours.

It never inserts alerts directly: the trigger raises all 17 from the readings. Those alerts are spread across the 48 hours like a real backlog:
- 4 incidents group 12 alerts. Two were resolved about a day or more before seeding, and two opened 10–19 hours before seeding are still being worked.
- 5 recent alerts are unassigned.

Seeding also writes `db/ground_truth.csv`, which labels each reading for AI Insights. All times are relative to the moment you seed.

## Requirements

- **Python 3.11.** `requirements.txt` pins the exact package versions the app was tested with.
- **PostgreSQL 15 or 16**, installed locally or run with Docker.
- **A web browser.**

## Run on macOS

1. **Install the tools** (with [Homebrew](https://brew.sh)):
   ```bash
   brew install python@3.11 postgresql@15
   ```
2. **Start PostgreSQL:**
   ```bash
   brew services start postgresql@15
   ```
   If it fails with "postmaster became multithreaded during startup", start it with a locale instead:
   ```bash
   LC_ALL=en_US.UTF-8 pg_ctl -D /opt/homebrew/var/postgresql@15 start
   ```
3. **Create the database user and databases** (once):
   ```bash
   psql -d postgres -c "CREATE ROLE noc_user LOGIN SUPERUSER PASSWORD 'noc_password';"
   createdb -O noc_user noc_db
   createdb -O noc_user noc_test_db
   ```
4. **Set up Python**, from the project folder:
   ```bash
   python3.11 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```
5. **Load the sample data and start the app:**
   ```bash
   python db/seed.py
   streamlit run app.py
   ```
   Then open http://localhost:8501.

## Run on Windows

1. **Install the tools:**
   - Python 3.11 from [python.org](https://www.python.org/downloads/). Tick "Add python.exe to PATH".
   - PostgreSQL 16 from the [EDB installer](https://www.postgresql.org/download/windows/). Remember the password you set for the `postgres` user. The installer starts PostgreSQL as a Windows service.

   Or, with winget:
   ```powershell
   winget install Python.Python.3.11 PostgreSQL.PostgreSQL.16
   ```
2. **Create the database user and databases** (once). Open a new PowerShell window. If `psql` is not found, use its full path, for example `& "C:\Program Files\PostgreSQL\16\bin\psql.exe"`.
   ```powershell
   psql -U postgres -c "CREATE ROLE noc_user LOGIN SUPERUSER PASSWORD 'noc_password';"
   psql -U postgres -c "CREATE DATABASE noc_db OWNER noc_user;"
   psql -U postgres -c "CREATE DATABASE noc_test_db OWNER noc_user;"
   ```
3. **Set up Python**, from the project folder:
   ```powershell
   py -3.11 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   copy .env.example .env
   ```
   If PowerShell refuses to run `Activate.ps1`, allow local scripts once, then activate again:
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```
   In Command Prompt, activate with `.venv\Scripts\activate.bat` instead.
4. **Load the sample data and start the app:**
   ```powershell
   python db\seed.py
   streamlit run app.py
   ```
   Then open http://localhost:8501.

## Run with Docker (macOS, Windows or Linux)

Docker Desktop runs PostgreSQL 16 for you, so you skip installing and configuring it:

```bash
docker compose up -d
docker compose exec postgres createdb -U noc_user noc_test_db
```

Then follow the Python steps for your system (macOS step 4 or Windows step 3), then load the data and start the app.

## Using the app

### Demo login credentials

Local development accounts loaded by `python db/seed.py`:

| Role | Username | Full Name | Password | Access |
|---|---|---|---|---|
| **IT Person (`OPERATOR`)** | `operator` | Asha Rao | `Operator@123` | Full operational access (edit devices/interfaces/links/metrics, Live mode, acknowledge alerts, manage incidents) |
| **IT Person (`OPERATOR`)** | `operator2` | Vikram Nair | `Operator@123` | Same as above |
| **IT Person (`OPERATOR`)** | `operator3` | Meera Iyer | `Operator@123` | Same as above |
| **Manager (`MANAGER`)** | `manager` | Rahul Menon | `Manager@123` | Read-only supervision (Analysis by time period, Reports, AI Insights, Audit Ledger) |

Five failed sign-in attempts lock an account for 15 minutes; inactive sessions sign out after 30 minutes.

- **Navigate** with the menus across the top (`Monitor`, `Operations`, and for managers `Analysis` and `Insights`). The `Database` menu screens are already built and tested in the project; add a role (`OPERATOR` / `MANAGER`) to their entries in `ALL_SECTIONS` in `app.py` to expose them.
- **Live** (status bar) starts and stops the simulated telemetry. While it is on, about two alerts a minute arrive as pop-ups, and the Dashboard updates every 5 seconds.
- **Light / Dark** (status bar) switches the whole app, including tables and charts. The choice stays while the app is running.
- **Refresh** (↻) reloads the data from PostgreSQL.

### Demo walkthrough

1. **Dashboard:** read the one-line purpose and the four questions.
2. **Monitor → Devices:** open `core-rtr-01` to see device → interface → IP and its links as source and as target.
3. **Turn on Live** on the Dashboard and wait for an alert pop-up raised by the trigger. Watch the counts, health ring and alert feed change.
4. **Operations → Alerts:** see the SLA breaches, acknowledge one to clear it, then select alerts and create an incident.
5. **Operations → Incidents:** set the incident to RESOLVED. `resolved_at` is stamped, its alerts are resolved, and its device returns to UP.
6. **Turn Live off** when you are done.

In the next phase, with the Database and Insights menus shown: Database → Reports for Queries 2, 3 and 4, Query 10's full trace and Query 7's EXPLAIN ANALYZE, then the Insights screens.

### Everyday use

- **Load or reset the sample data:** `python db/seed.py`. It creates the schema and the extension objects if they are missing, replaces all demo data, and prints the row counts.
- **Re-seed before a demo.** It makes every timestamp current again and removes everything Live mode added.
- **After pulling a new version,** run `python db/seed.py` once so new database objects are created.
- **Restart after code changes.** A running app keeps serving the old code; stop it with Ctrl+C and start it again.
- **Stop PostgreSQL:**
  - macOS: `brew services stop postgresql@15`
  - Windows: stop the `postgresql-x64-16` service in Services
  - Docker: `docker compose down`

## Run the tests

The tests use the separate `noc_test_db` database and roll back every change. Load it once, then run `pytest`.

macOS or Linux:
```bash
DATABASE_URL=postgresql://noc_user:noc_password@localhost:5432/noc_test_db python db/seed.py
pytest
```

Windows PowerShell:
```powershell
$env:DATABASE_URL="postgresql://noc_user:noc_password@localhost:5432/noc_test_db"; python db\seed.py; Remove-Item Env:DATABASE_URL
pytest
```

The 115 tests cover:
- **Constraints:** every constraint and business rule, plus a valid insert.
- **Triggers:** every alert threshold (warning, critical and just below), incident resolution, and the device-status triggers.
- **Views:** the derived resolution time and the SLA breach view.
- **Reports:** all ten report queries, and the index used by the latest-reading lookup.
- **Add-ons:** the live simulator, the read-only console and its guard, the query builder, the sandbox rollback, every chart type and export format, the anomaly detectors, and the audit ledger's tamper detection.

## Configuration

`.env` (copied from `.env.example`) holds three connection strings:

| Variable | Used for |
|---|---|
| `DATABASE_URL` | the app and the seed script |
| `READONLY_DATABASE_URL` | the read-only SQL Console (`noc_readonly` login, created by the seed) |
| `TEST_DATABASE_URL` | the tests; must differ from `DATABASE_URL` |

Where things are configured:
- **Response-time targets:** rows in the `alert_sla` table. Change them with SQL, for example `UPDATE alert_sla SET ack_minutes = 10 WHERE severity = 'CRITICAL';`.
- **Theme:** the dark-mode defaults and fonts (Space Grotesk and JetBrains Mono) are in `.streamlit/config.toml`. The light and dark colours and the console components are in `modules/theme.py`. The fonts load from Google Fonts, so without internet the app falls back to the browser's default fonts.
- **Passwords:** the ones in `.env.example`, `docker-compose.yml` and `db/extensions.sql` are local development values. Change them before exposing the database beyond your own machine.

## Project structure

```text
app.py                  Streamlit entry point: top menu, status bar, page header
.streamlit/config.toml  theme defaults: colours and fonts
db/schema.sql           the nine relations, indexes, the two core triggers and three views
db/extensions.sql       NOC automation (device-status triggers, alert_sla, v_sla_breaches), audit ledger,
                        anomaly scores, saved queries and the read-only role
db/seed.py              deterministic sample data
db/queries.sql          the named report queries
db/ground_truth.csv     anomaly labels written by the seed
modules/data_access.py  all application SQL
modules/simulator.py    live telemetry: generates readings; PostgreSQL raises the alerts
modules/theme.py        console look: light/dark modes, styles, icons, dashboard components
modules/dashboard.py    the Dashboard; the other modules/*.py files are one per screen, plus helpers
tests/                  pytest suite
docker-compose.yml      PostgreSQL 16 in Docker
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `DATABASE_URL is not set` | Copy `.env.example` to `.env` in the project folder. |
| "Cannot reach the database" or `connection refused` | PostgreSQL is not running; start it (see your system's steps). |
| `password authentication failed for user "noc_user"` | Create the user with the command in the setup steps, or fix the password in `.env`. |
| `permission denied to create role` | `noc_user` must be allowed to create roles; create it as shown above. |
| `relation "v_sla_breaches" does not exist` | The database is from an older version. Run `python db/seed.py`. |
| Charts are empty or times look old | Run `python db/seed.py` to reload the 48 hours of sample data. |
| The app shows an old screen after an update | Stop the app with Ctrl+C and start it again. |

## Out of scope

Live collection from real devices (SNMP), automatic device configuration and cloud deployment.
