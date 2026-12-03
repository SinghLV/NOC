"""Streamlit entry point: the page registry, top navigation and the shared shell (console bar, page header)."""
from collections import namedtuple
from pathlib import Path

import psycopg2
import streamlit as st
from dotenv import load_dotenv

from modules import (ai_insights, alerts, analytics, audit_ledger, dashboard, devices, incidents,
                     interfaces_ips, links_vlans, metrics, query_tools, report_center, reports, simulator, theme,
                     topology_3d)
from modules import data_access as db

load_dotenv(Path(__file__).with_name(".env"))
st.set_page_config(page_title="NOC Monitor", page_icon=":material/hub:", layout="wide")

# One entry per screen: navigation label and icon, URL, renderer, and the header shown above it.
Screen = namedtuple("Screen", "title icon url render heading subtitle actions")
ALL_SECTIONS = {
    "Monitor": [
        Screen("Dashboard", ":material/space_dashboard:", "dashboard", dashboard.render, "Enterprise network operations",
               "A Network Operations Centre monitors the company's network 24/7. This database records which devices exist, "
               "how they are connected, how they perform, and which alerts and incidents follow when something goes wrong.",
               [("Reports", ":material/query_stats:", "reports"), ("Record a reading", ":material/bolt:", "metrics")]),
        Screen("Devices", ":material/dns:", "devices", devices.render, "Devices",
               "Search, add, edit and delete network devices, and inspect each one's interfaces, links, readings and alerts.", []),
        Screen("Interfaces & IPs", ":material/settings_ethernet:", "interfaces", interfaces_ips.render, "Interfaces & IP addresses",
               "Add interfaces to a device and several IP addresses to one interface, stored one IP per row (1NF).", []),
        Screen("Links & VLANs", ":material/hub:", "links", links_vlans.render, "Links & VLANs",
               "Create links between devices, assign VLANs through the link_vlan junction table and see the topology.", []),
        Screen("Metrics", ":material/monitoring:", "metrics", metrics.render, "Monitoring metrics",
               "Record a reading (the trigger raises an alert when it crosses a threshold) and chart readings per device.", []),
    ],
    "Operations": [
        Screen("Alerts", ":material/notifications_active:", "alerts", alerts.render, "Alerts",
               "Filter and acknowledge alerts, and group related ones into a new or existing incident in one transaction.", []),
        Screen("Incidents", ":material/assignment_late:", "incidents", incidents.render, "Incidents",
               "Change an incident's status and see its alerts and its resolution time, derived from opened_at and resolved_at.", []),
    ],
    "Database": [
        Screen("Reports", ":material/query_stats:", "reports", reports.render, "Named report queries",
               "Each card runs one named query from db/queries.sql and shows a plain-English explanation and the live result.", []),
    ],
    "Insights": [
        Screen("Analytics Studio", ":material/insert_chart:", "analytics", analytics.render, "Analytics Studio",
               "Every chart is drawn from a SQL query on the live database; open 'SQL' under a chart to see it.", []),
        Screen("Query tools", ":material/terminal:", "query-tools", query_tools.render, "Query Builder & SQL Console",
               "Compose safe SQL from the catalog, run read-only queries as noc_readonly, or try changes in a sandbox "
               "that always rolls back.", []),
        Screen("Report Center", ":material/description:", "report-center", report_center.render, "Report Center",
               "Reports are built from the same SQL the app shows elsewhere; each section carries its SQL.", []),
        Screen("AI Insights", ":material/psychology:", "ai-insights", ai_insights.render, "AI Insights",
               "The trigger only knows fixed thresholds. These models learn what is normal for each device, flag unusual "
               "readings and are scored against the labels in db/ground_truth.csv, which are never used for fitting.", []),
        Screen("Audit Ledger", ":material/verified_user:", "audit-ledger", audit_ledger.render, "Audit Ledger",
               "Triggers append a hash-chained row for every incident and alert change, like blocks in a blockchain. "
               "UPDATE, DELETE and TRUNCATE are refused.", []),
        Screen("3D Topology", ":material/view_in_ar:", "topology-3d", topology_3d.render, "3D topology",
               "A rotatable view of devices and links, layered by network tier, coloured by status and sized by alert count.", []),
    ],
}

# Menus shown in the app. Database and Insights are held back for the next phase (shown directly in the lab);
# add them back to this list to show them again. Their screens and code stay in the project.
VISIBLE_SECTIONS = ["Monitor", "Operations"]
SECTIONS = {name: screens for name, screens in ALL_SECTIONS.items() if name in VISIBLE_SECTIONS}

pages = {section: [st.Page(s.render, title=s.title, icon=s.icon, url_path=s.url, default=s.url == "dashboard")
                   for s in screens] for section, screens in SECTIONS.items()}
page_by_url = {s.url: page for section, screens in SECTIONS.items() for s, page in zip(screens, pages[section])}
current = st.navigation(pages, position="top")
st.session_state["page_by_url"] = page_by_url  # lets the Dashboard link to other screens
section, screen = next((sec, s) for sec, screens in SECTIONS.items() for s in screens if s.title == current.title)
# Light/dark mode: when the switch below changes, update Streamlit's theme and rerun so tables and charts
# follow. This runs after st.navigation so the rerun stays on the current page.
if theme.apply_mode():
    st.rerun()


def load_status():
    """The connected database, or the reason it cannot be reached."""
    try:
        return db.query(db.APP_SQL["shell_status"]).iloc[0], None
    except (psycopg2.Error, RuntimeError) as exc:
        return None, str(exc).strip().splitlines()[0]


status, problem = load_status()
st.html(theme.css())

# ---------- Status bar: the app's name, the Live and Light/Dark switches and a refresh button ----------
LIVE_KEY = "live"


def live_tick():
    """While Live is on, inserts the next simulated readings and pops up each alert the database raised."""
    if st.session_state.get(LIVE_KEY):
        for severity, device, metric, value in simulator.tick():
            st.toast(f"**{severity}** alert on {device}: {metric} = {value}",
                     icon=":material/error:" if severity == "CRITICAL" else ":material/warning:")


live_every = simulator.TICK_SECONDS if st.session_state.get(LIVE_KEY) and status is not None else None
bar, live, mode, refresh = st.columns([14, 3, 4, 1], vertical_alignment="center")
bar.html(theme.console_bar())
st.fragment(live_tick, run_every=live_every)()
live.toggle(":material/sensors: Live", key=LIVE_KEY, disabled=status is None,
            help=f"Stream simulated readings every {simulator.TICK_SECONDS} s; the database raises the alerts")
mode.segmented_control("Theme", theme.MODES, key=theme.MODE_KEY, default=theme.current_mode(),
                       format_func=lambda m: f":material/{'light_mode' if m == 'Light' else 'dark_mode'}: {m}",
                       label_visibility="collapsed", on_change=theme.keep_mode)
refresh.button(":material/refresh:", key="refresh", help="Reload the data from PostgreSQL")

# ---------- Page header with optional actions ----------
path = [status.database if status is not None else "noc", section.lower(), screen.url]
actions_shown = [action for action in screen.actions if action[2] in page_by_url]  # skip links to hidden menus
if actions_shown:
    head, actions = st.columns([3, 2], vertical_alignment="bottom")
    head.html(theme.page_header(path, screen.heading, screen.subtitle))
    with actions.container(key="head_actions", horizontal=True, horizontal_alignment="right"):
        for label, action_icon, url in actions_shown:
            st.page_link(page_by_url[url], label=label, icon=action_icon)
else:
    st.html(theme.page_header(path, screen.heading, screen.subtitle))

if status is None:
    st.html(theme.alert_line("bad", "Cannot reach the database",
                             f"{problem}. Start PostgreSQL, check DATABASE_URL in .env, then run python db/seed.py."))
    st.stop()

current.run()
