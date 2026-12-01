"""Screen module for Dashboard."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q
import plotly.express as px

def render():
    d=q(db.APP_SQL['dashboard_device_status_counts']); a=q(db.APP_SQL['dashboard_open_alerts_by_severity']); i=q(db.APP_SQL['dashboard_open_incidents']); r=q(db.APP_SQL['dashboard_avg_resolution_minutes'])
    cols=st.columns(6)
    for col,status in zip(cols[:2],["UP","DOWN"]): col.metric(f"Devices {status}",int(d.loc[d.status==status,"n"].sum()) if not d.empty else 0)
    for col,sev in zip(cols[2:5],["CRITICAL","WARNING","INFO"]): col.metric(f"Open {sev.lower()} alerts",int(a.loc[a.severity==sev,"n"].sum()) if not a.empty else 0)
    cols[5].metric("Open incidents",int(i.iloc[0,0]) if not i.empty else 0); st.metric("Average resolution time (minutes)",round(float(r.iloc[0,0] or 0),1) if not r.empty else 0)
    l,rcol=st.columns(2)
    with l:
        trend=q(db.APP_SQL['dashboard_alerts_by_hour']); st.subheader("Alerts over time")
        if not trend.empty: st.plotly_chart(px.line(trend,x="hour",y="alerts",color="severity"),use_container_width=True)
        else: st.info("No alerts in the last 48 hours. Sample data is relative to the seed time; run python db/seed.py to refresh it.")
    with rcol:
        top=q(db.APP_SQL['dashboard_top_alert_devices']); st.subheader("Top devices by alerts")
        if not top.empty: st.plotly_chart(px.bar(top,x="device_name",y="alert_count"),use_container_width=True)
    st.subheader("Latest CPU per device"); st.dataframe(q(db.APP_SQL['dashboard_latest_cpu']),use_container_width=True,hide_index=True)
