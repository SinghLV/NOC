"""Streamlit entry point for the NOC prototype."""
from pathlib import Path
import streamlit as st
from dotenv import load_dotenv
from modules import (ai_insights, alerts, analytics, audit_ledger, dashboard, design_demo, devices, incidents,
                     interfaces_ips, links_vlans, metrics, query_tools, report_center, reports, topology_3d)

load_dotenv(Path(__file__).with_name(".env"))
st.set_page_config(page_title="NOC Monitor", page_icon="🖧", layout="wide")
st.title("Network Operations Center")
st.caption("Monitoring and incident management prototype · PostgreSQL-backed")
CORE_SCREENS = {
    "Dashboard": dashboard.render,
    "Devices": devices.render,
    "Interfaces and IPs": interfaces_ips.render,
    "Links and VLANs": links_vlans.render,
    "Metrics": metrics.render,
    "Alerts": alerts.render,
    "Incidents": incidents.render,
    "Reports (SQL Explorer)": reports.render,
    "Design and Constraints demo": design_demo.render,
}
ADDON_SCREENS = {
    "Analytics Studio": analytics.render,
    "Query Builder and SQL Console": query_tools.render,
    "Report Center": report_center.render,
    "AI Insights": ai_insights.render,
    "Audit Ledger": audit_ledger.render,
    "3D Topology": topology_3d.render,
}
SCREEN_RENDERERS = {**CORE_SCREENS, **ADDON_SCREENS}
page = st.sidebar.radio("Navigate", list(SCREEN_RENDERERS),
                        captions=[None] * (len(CORE_SCREENS) - 1) + ["Core screens above · add-ons below"]
                        + [None] * len(ADDON_SCREENS))
SCREEN_RENDERERS[page]()
