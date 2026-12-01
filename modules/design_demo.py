"""Screen module for Design and Constraints demo."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import err

def render():
    st.subheader("Schema and ER relationships"); st.write("Tables: network_device · device_interface · ip_address · network_link · vlan · link_vlan · monitoring_metric · incident · alert")
    st.markdown("network_device 1:N device_interface 1:N ip_address · network_device 1:N network_link (source and target) · network_link M:N vlan via link_vlan · network_device 1:N monitoring_metric 1:N alert · incident 1:N alert (optional on alert).")
    st.info("1NF: each IP has its own row. 2NF: link/VLAN pairs use a composite-key junction. 3NF: facts stay with device, metric, alert and incident; resolution duration is derived.")
    demos=[("Interface for a missing device",db.APP_SQL['demo_missing_device_interface']),("Duplicate MAC",db.APP_SQL['demo_duplicate_mac']),("Duplicate VLAN number",db.APP_SQL['demo_duplicate_vlan']), ("Link with identical endpoints",db.APP_SQL['demo_same_link_endpoint']), ("Duplicate link-VLAN pair",db.APP_SQL['demo_duplicate_link_vlan']), ("Metric without device",db.APP_SQL['demo_metric_missing_device']), ("Invalid alert severity",db.APP_SQL['demo_invalid_severity']), ("Delete device with interfaces",db.APP_SQL['demo_delete_referenced_device'])]
    for idx,(label,sql) in enumerate(demos):
        with st.expander(label):
            st.code(sql,language="sql")
            if st.button("Try operation (rollback)",key=f"demo{idx}"):
                try:
                    with db.connection() as conn:
                        conn.autocommit=False
                        with conn.cursor() as cur: cur.execute(sql)
                        conn.rollback(); st.warning("Operation succeeded; rolled back.")
                except Exception as exc: err(exc)
