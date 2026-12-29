"""Screen module for Incidents: who is handling each one, its alerts and resolution time; operators change status."""
import streamlit as st
from modules import auth, data_access as db
from modules.ui_common import q, err

STATES = ["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]


@st.dialog("Change incident status?")
def _confirm_status(incident_id, status):
    st.write(f"Set incident **#{incident_id}** to **{status}**?")
    if status == "RESOLVED":
        st.caption("The trigger stamps resolved_at and marks the incident's alerts RESOLVED.")
    if st.button("Confirm", type="primary"):
        try:
            db.execute(db.APP_SQL["incident_status_update"], (status, incident_id))
            st.rerun()
        except Exception as exc:
            err(exc)


def render():
    states = st.segmented_control("Show", STATES, selection_mode="multi", default=["OPEN", "IN_PROGRESS"],
                                  key="incident_states") or STATES
    incidents = q(db.APP_SQL["incidents_list"], (list(states),))
    st.dataframe(incidents, width="stretch", hide_index=True)
    if incidents.empty:
        st.info("No incidents in the chosen states.")
        return
    options = {f"#{x.incident_id} · {x.priority} · {x.description}": x for x in incidents.itertuples()}
    incident = options[st.selectbox("Incident details", list(options))]
    st.markdown(f"**Handled by:** {incident.handled_by if isinstance(incident.handled_by, str) else 'nobody yet'}")
    st.dataframe(q(db.APP_SQL["incident_resolution"], (incident.incident_id,)), width="stretch", hide_index=True)
    st.dataframe(q(db.APP_SQL["incident_alert_details"], (incident.incident_id,)), width="stretch", hide_index=True)
    if not auth.can_edit():
        return
    user = auth.current_user()
    c1, c2, c3 = st.columns([1, 1, 2], vertical_alignment="bottom")
    if c1.button("Take ownership", icon=":material/person_check:", disabled=incident.handled_by == user["full_name"]):
        try:
            db.execute(db.APP_SQL["incident_take_ownership"], (incident.incident_id, user["user_id"]))
            st.rerun()
        except Exception as exc:
            err(exc)
    status = c2.selectbox("New status", STATES, index=STATES.index(incident.incident_status))
    if c3.button("Update status", disabled=status == incident.incident_status):
        _confirm_status(incident.incident_id, status)
