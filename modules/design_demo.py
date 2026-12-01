"""Screen module for Design and Constraints demo: the ER design from the synopsis and rolled-back invalid operations."""
import pandas as pd
import streamlit as st
from modules import data_access as db
from modules.ui_common import err

# The eight ER relationships, named as in the synopsis's ER diagram, and where each one lives in the schema.
RELATIONSHIPS = pd.DataFrame([
    ("HAS INTERFACE", "network_device", "device_interface", "1 : N", "interface total", "device_interface.device_id NOT NULL"),
    ("HAS IP ADDRESS", "device_interface", "ip_address", "1 : N", "IP total", "ip_address.interface_id NOT NULL"),
    ("SOURCE OF", "network_device", "network_link", "1 : N", "link total", "network_link.source_device_id NOT NULL"),
    ("TARGET OF", "network_device", "network_link", "1 : N", "link total", "network_link.target_device_id NOT NULL"),
    ("CARRIES", "network_link", "vlan", "M : N", "partial", "junction relation link_vlan (link_id, vlan_id)"),
    ("HAS METRIC", "network_device", "monitoring_metric", "1 : N", "metric total", "monitoring_metric.device_id NOT NULL"),
    ("GENERATES", "monitoring_metric", "alert", "1 : N", "alert total", "alert.metric_id NOT NULL"),
    ("CREATES", "incident", "alert", "1 : N", "incident total, alert partial", "alert.incident_id nullable"),
], columns=["relationship", "one side", "many side", "cardinality", "participation", "mapped to"])

# The seven steps of ER-to-relational mapping and what each produced.
MAPPING = pd.DataFrame([
    ("1. Strong entities", "8 relations: network_device, device_interface, ip_address, network_link, vlan, monitoring_metric, alert, incident"),
    ("2. Weak entities", "none"),
    ("3. 1:1 relationships", "none"),
    ("4. 1:N relationships", "7 foreign keys on the N side: device_interface.device_id, ip_address.interface_id, "
                             "network_link.source_device_id, network_link.target_device_id, monitoring_metric.device_id, "
                             "alert.metric_id, alert.incident_id"),
    ("5. M:N relationships", "1 new relation: link_vlan (link_id, vlan_id) for CARRIES"),
    ("6. Multivalued attributes", "none"),
    ("7. n-ary relationships", "none"),
], columns=["step", "result"])

# Each normal form: the unnormalised relation, the dependency that breaks the form, and the split that fixes it.
NORMALIZATION = pd.DataFrame([
    ("1NF", "device_interface holding a nested list of IP addresses", "a repeating group: the IP list is not atomic",
     "ip_address becomes its own relation, one IP per row"),
    ("2NF", "one link-and-VLAN relation keyed by (link_id, vlan_id)",
     "partial dependencies: link_id → bandwidth, vlan_id → vlan_name", "network_link, vlan and link_vlan"),
    ("3NF", "one alert relation carrying metric and incident details",
     "transitive dependencies: alert_id → metric_id → metric details, alert_id → incident_id → incident details",
     "alert, monitoring_metric and incident"),
], columns=["normal form", "before", "problem", "split into"])


def render():
    st.subheader("ER design")
    st.write("Nine relations: network_device · device_interface · ip_address · network_link · vlan · link_vlan · "
             "monitoring_metric · alert · incident. The ER diagram has eight entities and eight relationships; "
             "SOURCE OF and TARGET OF are two relationships because a device plays two roles on a link.")
    # Static tables wrap long text instead of cutting it off, so every cell reads in full during the viva.
    st.table(RELATIONSHIPS.set_index("relationship"))
    st.markdown("**ER-to-relational mapping**")
    st.table(MAPPING.set_index("step"))
    st.markdown("**Normalisation up to 3NF**")
    st.table(NORMALIZATION.set_index("normal form"))
    st.info("In the final relations every non-key attribute depends on the key, the whole key and nothing but the key. "
            "Resolution time is derived from opened_at and resolved_at in v_incident_resolution_time, never stored.")

    st.subheader("Constraint demos")
    st.caption("Each button runs an invalid operation inside a transaction that is rolled back, and shows PostgreSQL's error.")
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
