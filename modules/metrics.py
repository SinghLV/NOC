"""Screen module for Metrics."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices
import plotly.express as px

def render():
    st.subheader("Record a metric"); d=devices()
    if not d.empty:
        opts={x.device_name:x.device_id for x in d.itertuples()}
        with st.form("metric"):
            dev=st.selectbox("Device",list(opts)); typ=st.selectbox("Type",["cpu_percent","memory_percent","bandwidth_mbps","latency_ms","packet_loss_percent"]); value=st.number_input("Value",min_value=0.0,value=50.0)
            if st.form_submit_button("Record"):
                try: db.execute(db.APP_SQL['metric_create'],(opts[dev],typ,value)); st.success("Reading inserted; the trigger may open an alert.")
                except Exception as exc: err(exc)
    m=q(db.APP_SQL['metrics_last_48h'])
    if not m.empty:
        selected=st.multiselect("Metric types",sorted(m.metric_type.unique()),default=sorted(m.metric_type.unique())); st.plotly_chart(px.line(m[m.metric_type.isin(selected)],x="recorded_at",y="metric_value",color="device_name",facet_row="metric_type"),use_container_width=True); st.dataframe(m.tail(100),use_container_width=True,hide_index=True)
    else:
        st.info("No readings in the last 48 hours. Sample data is relative to the seed time; run python db/seed.py to refresh it.")
