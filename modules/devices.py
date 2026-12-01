"""Screen module for Devices."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices, blank_if_null

def render():
    st.subheader("Devices"); df=devices(); term=st.text_input("Search")
    status_filter=st.multiselect("Filter by status",["UP","DOWN","DEGRADED","MAINTENANCE"])
    if term and not df.empty: df=df[df.device_name.str.contains(term,case=False,na=False)]
    if status_filter and not df.empty: df=df[df.status.isin(status_filter)]
    st.dataframe(df,use_container_width=True,hide_index=True)
    with st.expander("Add device"):
        with st.form("add_device"):
            name=st.text_input("Name"); typ=st.text_input("Type"); ip=st.text_input("Management IP"); status=st.selectbox("Status",["UP","DOWN","DEGRADED","MAINTENANCE"])
            if st.form_submit_button("Add"):
                try: db.execute(db.APP_SQL['device_create'],(name,typ or None,ip or None,status)); st.success("Added."); st.rerun()
                except Exception as exc: err(exc)
    all_d=devices()
    if not all_d.empty:
        ids={f"{x.device_name} (#{x.device_id})":x.device_id for x in all_d.itertuples()}; label=st.selectbox("Device detail",list(ids)); did=ids[label]; row=all_d[all_d.device_id==did].iloc[0]
        with st.form("edit_device"):
            statuses=["UP","DOWN","DEGRADED","MAINTENANCE"]
            name=st.text_input("Edit name",row.device_name); typ=st.text_input("Edit type",blank_if_null(row.device_type)); ip=st.text_input("Edit management IP",blank_if_null(row.management_ip)); status=st.selectbox("Edit status",statuses,index=statuses.index(row.status) if row.status in statuses else 0)
            if st.form_submit_button("Save"):
                try: db.execute(db.APP_SQL['device_update'],(name,typ or None,ip or None,status,did)); st.rerun()
                except Exception as exc: err(exc)
        if st.button("Delete device"):
            try: db.execute(db.APP_SQL['device_delete'],(did,)); st.success("Deleted."); st.rerun()
            except Exception as exc: err(exc)
        for title,sql,params in [("Interfaces and IPs",db.APP_SQL['device_interfaces_ips'],(did,)),("Links (as source and as target)",db.APP_SQL['device_links'],(did,did,did)),("Recent metrics",db.APP_SQL['device_recent_metrics'],(did,)),("Alerts",db.APP_SQL['device_alerts'],(did,))]:
            with st.expander(title): st.dataframe(q(sql,params),use_container_width=True,hide_index=True)
