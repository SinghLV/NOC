"""Screen module for Devices: search, details, and (operators only) add, edit and delete with validated input."""
import streamlit as st
from modules import auth, data_access as db, validation as check
from modules.ui_common import q, err, devices, blank_if_null

STATUSES = ["UP", "DOWN", "DEGRADED", "MAINTENANCE"]
TYPES = ["Router", "Firewall", "Distribution Switch", "Access Switch"]


def _device_form(key, row=None):
    """The add/edit form; returns ((name, type, ip, status), (vendor, model, site)) when submitted and valid."""
    with st.form(key, clear_on_submit=row is None):
        c1, c2, c3, c4 = st.columns(4)
        name = c1.text_input("Name", row.device_name if row is not None else "", placeholder="core-rtr-03", max_chars=49)
        typ = c2.selectbox("Type", TYPES, index=TYPES.index(row.device_type) if row is not None and row.device_type in TYPES else 0)
        ip = c3.text_input("Management IP", blank_if_null(row.management_ip) if row is not None else "", placeholder="10.0.0.9")
        status = c4.selectbox("Status", STATUSES, index=STATUSES.index(row.status) if row is not None and row.status in STATUSES else 0)
        c1, c2, c3 = st.columns(3)
        vendor = c1.text_input("Vendor", blank_if_null(row.vendor) if row is not None else "", placeholder="Cisco", max_chars=50)
        model = c2.text_input("Model", blank_if_null(row.model) if row is not None else "", placeholder="ASR 1001-X", max_chars=80)
        site = c3.text_input("Site", blank_if_null(row.site) if row is not None else "", placeholder="Bengaluru DC", max_chars=80)
        if not st.form_submit_button("Save" if row is not None else "Add device", type="primary"):
            return None
    name = name.strip().lower()
    problem = check.first_problem(check.device_name(name), check.ip_address(ip.strip(), required=True),
                                  check.text(vendor, "Vendor", 2, 50), check.text(model, "Model", 2, 80),
                                  check.text(site, "Site", 2, 80))
    if problem:
        st.error(problem)
        return None
    return (name, typ, ip.strip(), status), (vendor.strip(), model.strip(), site.strip())


@st.dialog("Delete device?")
def _confirm_delete(device_id, name):
    st.write(f"Delete **{name}**? This cannot be undone. PostgreSQL refuses it while the device still has "
             "interfaces, links or readings.")
    if st.button("Delete", type="primary"):
        try:
            db.execute(db.APP_SQL["device_delete"], (device_id,))
            st.rerun()
        except Exception as exc:
            err(exc)


def render():
    df = devices()
    c1, c2 = st.columns([2, 1])
    term = c1.text_input("Search by name, model or site", placeholder="e.g. cisco, 7050, Mumbai")
    status_filter = c2.multiselect("Status", STATUSES)
    if term:
        text = term.strip().lower()
        df = df[df[["device_name", "device_type", "vendor", "model", "site"]].fillna("").apply(
            lambda r: text in " ".join(r).lower(), axis=1)]
    if status_filter:
        df = df[df.status.isin(status_filter)]
    st.dataframe(df, width="stretch", hide_index=True)

    if auth.can_edit():
        with st.expander("Add a device"):
            values = _device_form("add_device")
            if values:
                try:
                    db.save_device(*values)
                    st.success(f"Added {values[0][0]}.")
                    st.rerun()
                except Exception as exc:
                    err(exc)

    all_d = devices()
    if all_d.empty:
        return
    ids = {f"{x.device_name} · {x.vendor or '?'} {x.model or ''}": x.device_id for x in all_d.itertuples()}
    did = ids[st.selectbox("Device details", list(ids))]
    row = all_d[all_d.device_id == did].iloc[0]
    if auth.can_edit():
        with st.expander("Edit or delete this device"):
            values = _device_form("edit_device", row)
            if values:
                try:
                    db.save_device(*values, device_id=did)
                    st.success("Saved.")
                    st.rerun()
                except Exception as exc:
                    err(exc)
            if st.button("Delete device", icon=":material/delete:"):
                _confirm_delete(did, row.device_name)
    for title, sql, params in [("Interfaces and IPs", db.APP_SQL["device_interfaces_ips"], (did,)),
                               ("Links (as source and as target)", db.APP_SQL["device_links"], (did, did, did)),
                               ("Recent readings", db.APP_SQL["device_recent_metrics"], (did,)),
                               ("Alerts", db.APP_SQL["device_alerts"], (did,))]:
        with st.expander(title):
            st.dataframe(q(sql, params), width="stretch", hide_index=True)
