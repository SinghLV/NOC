# Network Operations Centre (NOC) Monitoring and Incident Management System

A database-first prototype of the Network Operations Centre (NOC) that a large enterprise runs to watch its network around the clock. One normalised PostgreSQL database stores network devices, their interfaces and IP addresses, links between devices and the VLANs they carry, monitoring readings, the alerts those readings raise and the incidents opened to resolve them. A Streamlit web app on top, styled as a NOC operations console with light and dark modes, makes the database easy to explore and demonstrate.

Everything is traceable through foreign keys: **device → interface → IP address** and **device → metric reading → alert → incident**.

## Features

- **Nine relations in 3NF**: `network_device`, `device_interface`, `ip_address`, `network_link`, `vlan`, `link_vlan`, `monitoring_metric`, `alert`, `incident` (`db/schema.sql`).
- **Constraints**: primary, foreign, NOT NULL, UNIQUE (`mac_address`, `vlan_number`) and CHECK constraints. Wrong inserts are rejected, and the app explains why.
- **Triggers**: a reading over a threshold raises an alert automatically; resolving an incident stamps its time and resolves its alerts.
- **NOC automation in the database** (`db/extensions.sql`):
  - A critical alert marks its device DEGRADED; resolving the device's last critical alert brings it back UP.
  - `alert_sla` holds a response-time target per severity (critical 15 min, warning 60 min, info 4 h), and the view `v_sla_breaches` lists open alerts nobody acknowledged in time (Query 13). Acknowledging an alert clears its breach.
- **Live telemetry**: the **Live** switch streams simulated readings from every reporting device every 5 seconds. PostgreSQL raises the alerts, a pop-up announces each one, and the Dashboard redraws itself like a NOC wall screen. DOWN and MAINTENANCE devices send nothing.
- **Views and reports**: ten named SQL reports in `db/queries.sql`, shown in the app with their SQL and live results.
- **Console interface**: navigation across the top (Monitor, Operations, Database, Insights), a status bar with live indicators for critical alerts, open incidents, SLA breaches, ledger integrity and telemetry, the **Live** and **Light / Dark** switches, and a Dashboard with a network-health ring, alert, incident, MTTR and SLA tiles, an incident lifecycle pipeline and a live alert feed.
- **Screens**:
  - Dashboard, Devices, Interfaces and IPs, Links and VLANs (with a topology graph), Metrics, Alerts, Incidents.
  - Reports and a Design and Constraints screen (ER relationships, mapping, normalisation and rolled-back invalid operations).
  - Add-ons: Analytics Studio, Query Builder and read-only SQL Console with a Sandbox, Report Center (PDF, Excel, CSV, HTML), AI Insights (anomaly detection), a hash-chained Audit Ledger and a 3D topology.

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

## Everyday use

- **Load or reset the sample data:** `python db/seed.py`. It creates the schema if it is missing, replaces all demo data, and prints the row counts.
- **Re-seed before a demo.** Sample readings cover the 48 hours before seeding, so the Dashboard and Metrics charts empty out after about two days. Re-seeding also resets everything Live mode added. After pulling a new version, run it once so new database objects are created.
- **Live demo:** turn on **Live** in the status bar, stay on the Dashboard, and wait for the alert pop-ups (about two a minute). Group an alert into an incident on Alerts, resolve it on Incidents, and watch its device go back UP. Turn Live off when you are done.
- **Restart after code changes.** If the code changes while the app is running, stop it with Ctrl+C and start it again; a running app keeps serving the old code.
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

## Configuration

`.env` (copied from `.env.example`) holds three connection strings:

| Variable | Used for |
|---|---|
| `DATABASE_URL` | the app and the seed script |
| `READONLY_DATABASE_URL` | the read-only SQL Console (`noc_readonly` login, created by the seed) |
| `TEST_DATABASE_URL` | the tests; must differ from `DATABASE_URL` |

Use the **Light / Dark** switch in the status bar to change the theme; the whole app, including tables and charts, follows it, and the choice stays while the app is running. The dark-mode defaults and the fonts (Space Grotesk and JetBrains Mono) are in `.streamlit/config.toml`; the light and dark colours, the console components and their styles are in `modules/theme.py`. The fonts load from Google Fonts, so without internet the app falls back to the browser's default fonts.

The passwords in `.env.example`, `docker-compose.yml` and `db/extensions.sql` are local development values. Change them before exposing the database beyond your own machine.

## Database design

**Relationships.** A device has many interfaces, and an interface has many IP addresses. A device is the source or the target of many links. Links and VLANs are many-to-many through `link_vlan`. A device has many metric readings, a reading raises alerts, and an incident groups many alerts. `alert.incident_id` is nullable, so an alert may have no incident.

**Normalisation:**
- **1NF:** IP addresses are stored one per row in `ip_address`, not as a list.
- **2NF:** link and VLAN facts are split into `network_link`, `vlan` and the junction table `link_vlan`.
- **3NF:** metric and incident details live in their own relations, not inside `alert`.

Resolution time is derived in a view, never stored.

## Project structure

```text
app.py                  Streamlit entry point and navigation
.streamlit/config.toml  app theme: colours and fonts
db/schema.sql           the nine relations, indexes, triggers and views
db/extensions.sql       add-on tables: audit ledger, anomaly scores, saved queries, read-only role
db/seed.py              deterministic sample data
db/queries.sql          named report queries
db/ground_truth.csv     anomaly labels written by the seed
modules/data_access.py  all application SQL
modules/theme.py        console look: light/dark modes, styles, icons, status lights, dashboard components
modules/simulator.py    live telemetry: generates readings; PostgreSQL raises the alerts
modules/*.py            one module per screen, plus helpers
tests/                  pytest suite
docker-compose.yml      PostgreSQL 16 in Docker
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `DATABASE_URL is not set` | Copy `.env.example` to `.env` in the project folder. |
| `connection refused` | PostgreSQL is not running; start it (see your system's steps). |
| `password authentication failed for user "noc_user"` | Create the user with the command in step 2 or 3, or fix the password in `.env`. |
| `permission denied to create role` | `noc_user` must be allowed to create roles; create it as shown above. |
| Charts are empty | Re-run `python db/seed.py`. |
