# NOC Monitoring and Incident Management System

A PostgreSQL-backed mini-project for RVCE CSE DBMS. It demonstrates network inventory, metric monitoring, trigger-generated alerts, incident grouping, SQL reports and database constraints through a Streamlit interface. The whole chain is traceable: device → metric reading → alert → incident.

## Run with Docker

1. From this folder, start PostgreSQL: `docker compose up -d`.
2. Copy `.env.example` to `.env`. `seed.py`, the app and the tests load this file; alternatively export `DATABASE_URL` in your shell.
3. Install dependencies: `python -m pip install -r requirements.txt`. It pins the exact versions the app and tests were verified with on Python 3.11.
4. Create the schema and load deterministic sample rows: `python db/seed.py`.
5. Start the app: `streamlit run app.py`.

The compose service uses PostgreSQL 16, database `noc_db`, user `noc_user` and local development password `noc_password`. `db/extensions.sql` creates the `noc_readonly` role with the development password `change_me_readonly`, matching `READONLY_DATABASE_URL` in `.env.example`. These values are for a local classroom prototype; change them before exposing the database beyond the local machine. The connection always comes from `DATABASE_URL`.

## Run with local PostgreSQL

Create a PostgreSQL 15 or 16 database and user, set `DATABASE_URL` to a psycopg2-compatible URL (for example `postgresql://user:password@localhost:5432/noc_db`), then run steps 3–5 above. `seed.py` creates the schema if it does not exist and resets the demo tables on each run. The user needs permission to create roles the first time, because `db/extensions.sql` creates the read-only `noc_readonly` role.

Homebrew on macOS: if `pg_ctl` stops with "postmaster became multithreaded during startup", start it with a locale set, for example `LC_ALL=en_US.UTF-8 pg_ctl -D /opt/homebrew/var/postgresql@15 start`.

**Before a demo, re-run `python db/seed.py`.** Sample readings are generated relative to the time you seed (the last 48 hours), so the Dashboard and Metrics charts and the "no metric in the last 6 hours" report depend on a recent seed.

## Data model

Nine relations in 3NF/BCNF, defined in `db/schema.sql` exactly as specified:

| Table | Holds |
|---|---|
| `network_device` | routers, firewalls and switches with type, management IP and status |
| `device_interface` | interfaces of a device, unique MAC address |
| `ip_address` | one IP address per row for an interface |
| `network_link` | a link from a source device to a different target device |
| `vlan` | VLAN name and unique number (1–4094) |
| `link_vlan` | junction table: which VLANs each link carries |
| `monitoring_metric` | timestamped readings (CPU, memory, bandwidth, latency, packet loss) |
| `alert` | an alert raised by one metric reading, optionally grouped under an incident |
| `incident` | an incident an engineer opens, works on and resolves |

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

Triggers: `trg_metric_raises_alert` inserts an OPEN alert when a reading crosses a threshold (CPU ≥ 80/90, memory ≥ 85/95, latency ≥ 100/250 ms, packet loss ≥ 2/5 %, bandwidth never alerts). `trg_incident_resolved` stamps `resolved_at` when an incident becomes RESOLVED and resolves its alerts. Views: `v_open_incidents`, `v_device_alert_counts`, `v_incident_resolution_time`.

**Normalization.** 1NF: every attribute is atomic, so an interface with several addresses stores each IP as its own row in `ip_address` instead of a list. 2NF: the many-to-many link/VLAN relationship is split into the `link_vlan` junction table whose key is `(link_id, vlan_id)`, so no VLAN fact depends on only part of a composite key. 3NF: alerts hold only alert facts and reach the metric (value, type, time, device) and the incident (priority, status, times) through foreign keys, so no non-key attribute depends on another non-key attribute. Resolution time is derived from `opened_at` and `resolved_at` in a view, never stored.

## Business rules and design choices

- Rules enforced in SQL: distinct link endpoints (CHECK), unique MAC and VLAN number (UNIQUE), an alert needs a metric reading (NOT NULL FK), deleting a parent that still has children is refused (FK without cascade). The app turns these errors into a short message and also shows the exact PostgreSQL error.
- "An incident must have at least one alert" cannot be a plain constraint because the foreign key is on the alert side, so the app creates the incident and attaches the selected alerts in one transaction and rolls back if any alert is already taken. The seed does the same.
- The seed inserts only metric readings; every alert comes from the trigger. Four incidents group three related alerts each, two are resolved with an explicit realistic `resolved_at`, and five alerts stay unassigned.
- The Reports screen reads `db/queries.sql` directly, so the SQL shown in the app is the SQL in the file.
- Query 7 (latest reading per device and type) ranks every row, so PostgreSQL scans the whole table. The screen also shows Query 7b, a one-device lookup whose `EXPLAIN ANALYZE` uses `idx_metric_device_time`.
- The "metric with no device" demo inserts a reading for a device id that does not exist (FK violation).

## Screens

Core: Dashboard, Devices, Interfaces and IPs, Links and VLANs (with topology graph), Metrics, Alerts (filter, acknowledge, group into incidents), Incidents, Reports (SQL Explorer) and the Design and Constraints demo, which runs each invalid operation inside a transaction that is rolled back.

Add-ons: Analytics Studio, Query Builder and SQL Console (with Sandbox mode), Report Center, AI Insights, Audit Ledger and 3D Topology, described below.

## Add-on features

The add-ons never change the nine core tables. They read them, and write only to the extension objects in `db/extensions.sql` (run by `seed.py`, safe to re-run): `audit_log` (written by triggers), `anomaly_score`, `saved_query` and the `noc_readonly` role. All their SQL is in `modules/data_access.py`; the Python helpers (`charts.py`, `sql_guard.py`, `anomaly.py`, `ledger.py`, `report_export.py`) contain no SQL.

- **Analytics Studio** shows six preset charts and a chart switcher with 14 chart types: bar, horizontal bar, stacked bar, line, area, pie, donut, treemap, sunburst, heatmap, funnel, scatter, box and histogram. It works over ten SQL datasets, each with its SQL visible. One dataset joins readings to an inline `VALUES` table of the trigger's thresholds. Chart types that do not fit the chosen columns say why.
- **Query Builder** composes SQL with `psycopg2.sql`. Table and column names are checked against `information_schema` and quoted; values are always bound parameters. It supports filters, GROUP BY with an aggregate, ORDER BY and LIMIT. The generated SQL is shown, can be charted and can be saved for the console.
- **SQL Console** is read-only, with defence in depth:
  - `sql_guard.py` allows one SELECT/WITH/EXPLAIN/VALUES/TABLE/SHOW statement and rejects data-changing CTEs.
  - The query runs in a `READ ONLY` transaction with a 5 s timeout and a 1000-row cap, and is always rolled back.
  - With `READONLY_DATABASE_URL` set it logs in as `noc_readonly`, which only has SELECT grants.
- **Sandbox mode** runs up to 10 SELECT/INSERT/UPDATE/DELETE statements in one transaction, so triggers fire and you can see their effect, then always rolls back. Row counts before, inside and after the transaction prove it. Transaction control, DDL, COPY and server functions a rollback cannot undo are refused. Identity numbers used inside the sandbox are not reused, because PostgreSQL does not roll back sequences.
- **Report Center** builds a NOC status report, an incident report (Query 10 trace plus Query 12 ledger trail) or any named query as PDF (reportlab), Excel (openpyxl, with a Summary sheet), CSV (a ZIP of CSV and SQL files when there are several sections) or self-contained HTML. Every section carries its SQL.
- **AI Insights** compares three detectors against the labels in `db/ground_truth.csv`; labels are never used for fitting:
  - Static thresholds: the alerts the trigger raised.
  - A per-device z-score: classic or robust (median/MAD).
  - An Isolation Forest (scikit-learn, `random_state=42`) over two features: how unusual a reading is for its device, and for its metric across all devices.
  
  It reports precision, recall, F1 and subtle anomalies caught, with threshold and contamination sweeps and a list of false alarms. On the seed data, thresholds catch 17 of 25 anomalies (none of the 8 subtle ones); the z-score at 2.5 and the Isolation Forest at 5% contamination catch all 25, with 1 and 5 false alarms.
  
  The screen states the caveats:
  - The data and labels are synthetic.
  - With 10 readings per group a classic |z| can never exceed √(n−1) = 3.0.
  - Isolation Forest results swing with the contamination guess.
  - Scoring is offline.
  
  Saved scores go to `anomaly_score`, and `v_anomalies_without_alert` (Query 11) lists flagged readings that raised no alert.
- **Audit Ledger** shows the hash chain:
  - Verification runs both in PostgreSQL (`fn_verify_audit_chain()`) and independently in Python (`ledger.py` recomputes every SHA-256).
  - It shows the head hash to keep as an anchor, the newest blocks and the Query 12 trail.
  - Buttons try UPDATE, DELETE and TRUNCATE, which the append-only triggers refuse.
  - The tamper demo disables the guard inside a rolled-back transaction and edits a block (detected at that block), deletes one (detected at the next block), or forges the chain by rehashing every later block. Only the changed head hash reveals a forgery, which is the honest limit of a hash chain without an external anchor.
- **3D Topology** draws a rotatable plotly 3D view, layered by tier (routers, firewalls, distribution, access) or force-directed. Nodes are coloured by status and sized by alert count; links are coloured by status and list their VLANs on hover.

Labels: `seed.py` writes `db/ground_truth.csv` with one row per seeded reading: `is_anomaly`, `kind` (normal, threshold or subtle) and a reason. Readings added later have no label and are left out of the evaluation.

## Tests

`pytest` reads `TEST_DATABASE_URL` from `.env` and refuses to run against the same database as `DATABASE_URL`. Every test runs in a transaction that is rolled back. One-time setup of the separate test database:

```bash
createdb -U noc_user noc_test_db
DATABASE_URL=postgresql://noc_user:noc_password@localhost:5432/noc_test_db python db/seed.py
pytest
```

With Docker, create the database with `docker compose exec postgres createdb -U noc_user noc_test_db` instead.

The core tests cover every business rule and a valid insert, every trigger threshold (warning, critical and just below), resolution stamping, the derived resolution time, all ten report queries and the index used by the latest-reading lookup.

The add-on tests cover:
- **SQL guard:** the console and sandbox accept and reject the right statements.
- **Read-only access:** the read-only transaction and the `noc_readonly` grants.
- **Query builder:** the exact SQL it composes, and that it rejects injected names.
- **Sandbox:** it shows a trigger's effect and still rolls back, including after an error.
- **Analytics:** every preset query and every chart type.
- **Reports:** every export format, plus time zones, durations and HTML escaping in reports.
- **AI Insights:** the labels, the detectors (including that the models find the subtle anomalies thresholds miss) and saving scores for Query 11.
- **Ledger:** Python and PostgreSQL agree, the append-only guard holds, and all three tamper attacks are detected and rolled back.

The app's own connections are pointed at the test database only for code that never commits.

## Out of scope

Live SNMP collection, real device configuration, user login and roles, and cloud deployment.
