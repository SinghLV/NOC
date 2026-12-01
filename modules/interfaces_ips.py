"""Screen module for Interfaces and IPs."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices

def render():
    st.subheader("Interfaces and IP addresses"); d=devices()
    if not d.empty:
        opts={f"{x.device_name} (#{x.device_id})":x.device_id for x in d.itertuples()}
        with st.form("new_interface"):
            dev=st.selectbox("Device",list(opts)); name=st.text_input("Interface name",placeholder="Gi0/1"); mac=st.text_input("MAC address"); status=st.selectbox("Status",["UP","DOWN"])
            if st.form_submit_button("Add interface"):
                try: db.execute(db.APP_SQL['interface_create'],(opts[dev],name,mac or None,status)); st.success("Interface added.")
                except Exception as exc: err(exc)
        ints=q(db.APP_SQL['interfaces_list'])
        if not ints.empty:
            io={f"{x.device_name}/{x.interface_name} (#{x.interface_id})":x.interface_id for x in ints.itertuples()}
            with st.form("new_ips"):
                iface=st.selectbox("Interface",list(io)); ips=st.text_area("IP addresses, one per line"); mask=st.text_input("Subnet mask","255.255.255.0")
                if st.form_submit_button("Add IP rows"):
                    try:
                        values=[x.strip() for x in ips.splitlines() if x.strip()]
                        if not values: raise ValueError("Enter at least one IP address.")
                        with db.connection() as conn,conn.cursor() as cur:
                            for value in values: cur.execute(db.APP_SQL['ip_create'],(io[iface],value,mask or None))
                        st.success(f"Added {len(values)} separate IP row(s).")
                    except Exception as exc: err(exc)
    st.dataframe(q(db.APP_SQL['interfaces_with_ips']),use_container_width=True,hide_index=True)
