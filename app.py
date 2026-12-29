"""Streamlit entry point: sign-in, role-based top navigation and the shared shell (status bar, page header)."""
from collections import namedtuple
from pathlib import Path

import psycopg2
import streamlit as st
from dotenv import load_dotenv

from modules import (ai_insights, alerts, analysis, analytics, ask, audit_ledger, auth, dashboard, devices, incidents,
                     interfaces_ips, links_vlans, login, metrics, query_tools, report_center, reports, simulator, theme,
                     topology_3d)
from modules import data_access as db

load_dotenv(Path(__file__).with_name(".env"))
st.set_page_config(page_title="NOC Monitor", page_icon=":material/hub:", layout="wide")

OPERATOR, MANAGER = "OPERATOR", "MANAGER"
BOTH = (OPERATOR, MANAGER)

# One entry per screen: navigation label and icon, URL, renderer, header, header actions and the roles that may open it.
# Operators run the network; managers supervise read-only. Screens with no role are built but held back for later.
Screen = namedtuple("Screen", "title icon url render heading subtitle actions roles")
ALL_SECTIONS = {
    "Monitor": [
        Screen("Dashboard", ":material/space_dashboard:", "dashboard", dashboard.render, "Enterprise network operations",
               "A Network Operations Centre monitors the company's network 24/7. This database records which devices exist, "
               "how they are connected, how they perform, and which alerts and incidents follow when something goes wrong.",
               [("Analysis", ":material/analytics:", "analysis"), ("Record a reading", ":material/bolt:", "metrics")], BOTH),
        Screen("Devices", ":material/dns:", "devices", devices.render, "Devices",
               "Search devices by name, model or site, and inspect each one's interfaces, links, readings and alerts.", [], BOTH),
        Screen("Interfaces & IPs", ":material/settings_ethernet:", "interfaces", interfaces_ips.render, "Interfaces & IP addresses",
               "Add interfaces to a device and several IP addresses to one interface, stored one IP per row (1NF).", [],
               (OPERATOR,)),
        Screen("Links & VLANs", ":material/hub:", "links", links_vlans.render, "Links & VLANs",
               "Create links between devices, assign VLANs through the link_vlan junction table and see the topology.", [],
               (OPERATOR,)),
        Screen("Metrics", ":material/monitoring:", "metrics", metrics.render, "Monitoring metrics",
               "Record a reading (the trigger raises an alert when it crosses a threshold) and chart readings per device.", [],
               (OPERATOR,)),
    ],
    "Operations": [
        Screen("Alerts", ":material/notifications_active:", "alerts", alerts.render, "Alerts",
               "Click a chart slice (or the chip under it) to filter, then acknowledge alerts or group them into an incident.", [], BOTH),
        Screen("Incidents", ":material/assignment_late:", "incidents", incidents.render, "Incidents",
               "Who is handling each incident, its status, its alerts and its resolution time.", [], BOTH),
    ],
    "Analysis": [
        Screen("Analysis", ":material/analytics:", "analysis", analysis.render, "Analysis by time period",
               "Pick a period to see alert trends, resolution times, SLA compliance, and which devices, models and "
               "resources cross thresholds most.", [], (MANAGER,)),
        Screen("Reports", ":material/description:", "reports", report_center.render, "Reports",
               "Generate a report for any time period and download it as PDF, Excel, CSV or HTML.", [], (MANAGER,)),
    ],
    "Insights": [
        Screen("Ask the NOC", ":material/forum:", "ask", ask.render, "Ask the NOC",
               "Ask a question in plain English; it is turned into a safe SQL query on the live database.", [], BOTH),
        Screen("AI Insights", ":material/psychology:", "ai-insights", ai_insights.render, "AI Insights",
               "The trigger only knows fixed thresholds. These models learn what is normal for each device, flag unusual "
               "readings and are scored against the labels in db/ground_truth.csv, which are never used for fitting.", [],
               (MANAGER,)),
        Screen("Audit Ledger", ":material/verified_user:", "audit-ledger", audit_ledger.render, "Audit Ledger",
               "Triggers append a hash-chained row for every incident and alert change, like blocks in a blockchain. "
               "UPDATE, DELETE and TRUNCATE are refused.", [], (MANAGER,)),
    ],
    # Built and tested, held back for a later phase: add a role to show one.
    "Database": [
        Screen("Named queries", ":material/query_stats:", "named-queries", reports.render, "Named report queries",
               "Each card runs one named query from db/queries.sql and shows a plain-English explanation and the live result.",
               [], ()),
        Screen("Analytics Studio", ":material/insert_chart:", "analytics-studio", analytics.render, "Analytics Studio",
               "Every chart is drawn from a SQL query on the live database.", [], ()),
        Screen("Query tools", ":material/terminal:", "query-tools", query_tools.render, "Query Builder & SQL Console",
               "Compose safe SQL, run read-only queries, or try changes in a sandbox that always rolls back.", [], ()),
        Screen("3D Topology", ":material/view_in_ar:", "topology-3d", topology_3d.render, "3D topology",
               "A rotatable view of devices and links, layered by network tier.", [], ()),
    ],
}

# ---------- Sign-in: nothing else is shown until someone signs in (and again after 30 idle minutes) ----------
if not auth.still_active():
    if theme.apply_mode():
        st.rerun()
    st.html(theme.css())
    login.render()
    st.stop()
user = auth.current_user()

SECTIONS = {name: [s for s in screens if user["role"] in s.roles] for name, screens in ALL_SECTIONS.items()}
SECTIONS = {name: screens for name, screens in SECTIONS.items() if screens}
pages = {section: [st.Page(s.render, title=s.title, icon=s.icon, url_path=s.url, default=s.url == "dashboard")
                   for s in screens] for section, screens in SECTIONS.items()}
page_by_url = {s.url: page for section, screens in SECTIONS.items() for s, page in zip(screens, pages[section])}
current = st.navigation(pages, position="top")
st.session_state["page_by_url"] = page_by_url  # lets the Dashboard link to other screens
section, screen = next((sec, s) for sec, screens in SECTIONS.items() for s in screens if s.title == current.title)
# Light/dark mode: update Streamlit's theme and rerun so tables and charts follow. This runs after st.navigation so
# the rerun stays on the current page.
if theme.apply_mode():
    st.rerun()
st.html(theme.css())


def load_status():
    """The connected database, or the reason it cannot be reached."""
    try:
        return db.query(db.APP_SQL["shell_status"]).iloc[0], None
    except (psycopg2.Error, RuntimeError) as exc:
        return None, str(exc).strip().splitlines()[0]


status, problem = load_status()

# ---------- Status bar: name, signed-in user, Live (operators), light/dark and refresh ----------
LIVE_KEY = "live"
if not auth.can_edit():
    st.session_state[LIVE_KEY] = False  # managers supervise; they do not inject readings


def live_tick():
    """While Live is on, inserts the next simulated readings and pops up each alert the database raised."""
    if st.session_state.get(LIVE_KEY):
        for severity, device, metric, value in simulator.tick():
            st.toast(f"**{severity}** alert on {device}: {metric} = {value}",
                     icon=":material/error:" if severity == "CRITICAL" else ":material/warning:")


def account_menu():
    """The signed-in user's name and role, with change password and sign out."""
    with st.popover(f"{user['full_name']} · {user['role'].title()}", icon=":material/account_circle:",
                    width="stretch"):
        st.caption(f"Signed in as **{user['username']}**")
        with st.form("change_password", clear_on_submit=True):
            current_pw = st.text_input("Current password", type="password", max_chars=128)
            new_pw = st.text_input("New password", type="password", max_chars=128,
                                   help="At least 8 characters with upper and lower case, a digit and a symbol.")
            confirm_pw = st.text_input("Repeat new password", type="password", max_chars=128)
            if st.form_submit_button("Change password"):
                ok, message = auth.change_password(user["user_id"], current_pw, new_pw, confirm_pw)
                (st.success if ok else st.error)(message)
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            auth.sign_out()
            st.rerun()


live_every = simulator.TICK_SECONDS if st.session_state.get(LIVE_KEY) and status is not None else None
bar, account, live, mode, refresh = st.columns([11, 4, 2.4, 3.6, 1], vertical_alignment="center")
bar.html(theme.console_bar())
with account:
    account_menu()
st.fragment(live_tick, run_every=live_every)()
if auth.can_edit():
    live.toggle(":material/sensors: Live", key=LIVE_KEY, disabled=status is None,
                help=f"Stream simulated readings every {simulator.TICK_SECONDS} s; the database raises the alerts")
mode.segmented_control("Theme", theme.MODES, key=theme.MODE_KEY, default=theme.current_mode(),
                       format_func=lambda m: f":material/{'light_mode' if m == 'Light' else 'dark_mode'}: {m}",
                       label_visibility="collapsed", on_change=theme.keep_mode)
refresh.button(":material/refresh:", key="refresh", help="Reload the data from PostgreSQL")

# ---------- Page header with optional actions ----------
path = [status.database if status is not None else "noc", section.lower(), screen.url]
actions_shown = [action for action in screen.actions if action[2] in page_by_url]  # only screens this role can open
if actions_shown:
    head, actions = st.columns([3, 2], vertical_alignment="bottom")
    head.html(theme.page_header(path, screen.heading, screen.subtitle))
    with actions.container(key="head_actions", horizontal=True, horizontal_alignment="right"):
        for label, action_icon, url in actions_shown:
            st.page_link(page_by_url[url], label=label, icon=action_icon)
else:
    st.html(theme.page_header(path, screen.heading, screen.subtitle))
if not auth.can_edit():
    st.caption(":material/visibility: Manager view: read-only supervision. Changes are made by operators.")

if status is None:
    st.html(theme.alert_line("bad", "Cannot reach the database",
                             f"{problem}. Start PostgreSQL, check DATABASE_URL in .env, then run python db/seed.py."))
    st.stop()

current.run()
