"""Screen module for Alerts."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices

def render():
    breaches=q(db.APP_SQL['sla_breaches'])
    if not breaches.empty:
        with st.expander(f":red[●] {len(breaches)} alerts are past their response time (SLA)",expanded=True):
            st.caption("Open alerts nobody acknowledged within the target for their severity (alert_sla: critical 15 min, warning 60 min, info 4 h). Acknowledge one below to stop its clock.")
            st.dataframe(breaches,use_container_width=True,hide_index=True)
    c1,c2,c3=st.columns(3); sev=c1.multiselect("Severity",["INFO","WARNING","CRITICAL"],default=["INFO","WARNING","CRITICAL"]); statuses=c2.multiselect("Status",["OPEN","ACKNOWLEDGED","RESOLVED"],default=["OPEN","ACKNOWLEDGED"]); d=devices(); device=c3.selectbox("Device",["All"]+d.device_name.tolist())
    alerts=db.alerts_for_filter(sev,statuses,device); st.dataframe(alerts,use_container_width=True,hide_index=True); free=alerts[alerts.incident_id.isna()] if not alerts.empty else alerts
    if not free.empty:
        selected=st.multiselect("Unassigned alert IDs",free.alert_id.tolist())
        with st.form("new_incident"):
            desc=st.text_input("Incident description"); priority=st.selectbox("Priority",["LOW","MEDIUM","HIGH","CRITICAL"],index=2)
            if st.form_submit_button("Create incident and attach"):
                try: st.success(f"Created incident #{db.create_incident_for_alerts(desc,priority,selected)}"); st.rerun()
                except Exception as exc: err(exc)
        active=q(db.APP_SQL['active_incidents'])
        if not active.empty:
            io={f"#{x.incident_id}: {x.description}":x.incident_id for x in active.itertuples()}; label=st.selectbox("Existing incident",list(io)); selected2=st.multiselect("Alerts to attach",free.alert_id.tolist(),key="existing")
            if st.button("Attach alerts"):
                try: db.create_incident_for_alerts("", "LOW", selected2,io[label]); st.success("Attached."); st.rerun()
                except Exception as exc: err(exc)
    aid=st.number_input("Alert ID to acknowledge",min_value=1,step=1)
    if st.button("Acknowledge"):
        try: db.execute(db.APP_SQL['alert_acknowledge'],(int(aid),)); st.success("Acknowledged if currently open.")
        except Exception as exc: err(exc)
