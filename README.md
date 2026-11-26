# NOC Monitoring and Incident Management System

A PostgreSQL-backed mini-project for RVCE CSE DBMS. It demonstrates network inventory, metric monitoring, trigger-generated alerts, incident grouping, SQL reports and database constraints through a Streamlit interface.

## Run with Docker

1. From this folder, start PostgreSQL: `docker compose up -d`.
2. Copy `.env.example` to `.env` and export its value: `set -a; source .env; set +a`.
3. Install dependencies: `python -m pip install -r requirements.txt`.
4. Create the schema and load deterministic sample rows: `python db/seed.py`.
5. Start the app: `streamlit run app.py`.

The compose service uses PostgreSQL 16, database `noc_db`, user `noc_user` and local development password `noc_password`. These values are for a local classroom prototype; change them before exposing the database beyond the local machine. The connection always comes from `DATABASE_URL`.

## Run with local PostgreSQL

Create a PostgreSQL 15 or 16 database and user, set `DATABASE_URL` to a psycopg2-compatible URL (for example `postgresql://user:password@localhost:5432/noc_db`), then run steps 3–5 above. `seed.py` creates the schema if it does not exist and resets the demo tables on each run.

## Data model

The nine relations are `network_device`, `device_interface`, `ip_address`, `network_link`, `vlan`, `link_vlan`, `monitoring_metric`, `incident` and `alert`.

- A device has many interfaces; an interface has many IP address rows.
- Devices are the source and target of links. Links carry VLANs through the many-to-many `link_vlan` relation.
- Devices have many monitoring metrics; each alert references a metric. Alerts can optionally reference an incident, while incident grouping is enforced by the application transaction.
- Metric threshold and incident resolution triggers generate alerts and resolve attached alerts. Views provide open incident counts, per-device alert counts and derived resolution durations.

The design reaches 3NF by storing each IP address as a separate row (1NF), representing the many-to-many link/VLAN relationship with a junction table whose composite key is `(link_id, vlan_id)` (2NF), and keeping device, metric, alert and incident facts with their respective entities rather than duplicating them across relations (3NF). Resolution time is derived from `opened_at` and `resolved_at` in a view, never stored.

## Reports and viva demo

`db/queries.sql` contains ten named SQL reports covering joins, grouping, subqueries, window functions and views. The SQL Explorer displays each query, a plain-language explanation and its result. It also shows `EXPLAIN ANALYZE` for the latest-metric query. The Design and Constraints page demonstrates the ER structure and rolls back invalid operations so the seeded data remains intact.

## Tests

Set `TEST_DATABASE_URL` to a separate disposable PostgreSQL database that already has the project schema and seed data, then run `pytest`. Tests use a transaction and roll back after each case. Do not point `TEST_DATABASE_URL` at a database containing data you need to preserve.

## Future work

Live SNMP collection, real device configuration, user login and roles, machine learning, and cloud deployment are outside this prototype's scope.
