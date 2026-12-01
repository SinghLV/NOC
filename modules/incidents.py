"""Screen module for Incidents."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err

def render():
    st.subheader("Incidents"); inc=q(db.APP_SQL['incidents_list']); st.dataframe(inc,use_container_width=True,hide_index=True)
    if not inc.empty:
        opts={f"#{x.incident_id}: {x.description}":x.incident_id for x in inc.itertuples()}; label=st.selectbox("Incident detail",list(opts)); iid=opts[label]
        st.dataframe(q(db.APP_SQL['incident_resolution'],(iid,)),use_container_width=True,hide_index=True); st.dataframe(q(db.APP_SQL['incident_alert_details'],(iid,)),use_container_width=True,hide_index=True)
        status=st.selectbox("New status",["OPEN","IN_PROGRESS","RESOLVED","CLOSED"])
        if st.button("Update incident"):
            try: db.execute(db.APP_SQL['incident_status_update'],(status,iid)); st.success("Updated."); st.rerun()
            except Exception as exc: err(exc)
