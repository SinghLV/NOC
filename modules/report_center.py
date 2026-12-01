"""Screen module for the Report Center: build a report from SQL sections and download it as PDF, Excel, CSV or HTML."""
import streamlit as st
from modules import data_access as db, report_export as rx
from modules.ui_common import q, devices

TEMPLATES = ["NOC status report", "Incident report", "Single named query"]


def _status_charts():
    """Two bar charts for the status report, drawn from Analytics Studio presets."""
    presets = {p.name: p for p in db.ANALYTICS_PRESETS}
    severity = q(presets["Alerts by severity"].sql)
    per_device = q(presets["Alerts by device and severity"].sql).groupby("device_name", as_index=False)["alerts"].sum()
    charts = []
    if not severity.empty:
        charts.append(("Alerts by severity", rx.chart_png(severity, "severity", "alerts", "Alerts by severity")))
    if not per_device.empty:
        charts.append(("Alerts by device", rx.chart_png(per_device, "device_name", "alerts", "Alerts by device")))
    return charts


def _choose_sections(template):
    """Ask for the template's options; returns (report title, function returning ([(title, sql, df)], charts))."""
    if template == "NOC status report":
        chosen = st.multiselect("Sections", list(db.STATUS_REPORT_SECTIONS), default=list(db.STATUS_REPORT_SECTIONS))
        with_charts = st.checkbox("Include charts (PDF and HTML)", value=True)
        return template, lambda: (
            [db.report_section(title, *db.STATUS_REPORT_SECTIONS[title]) for title in chosen],
            _status_charts() if with_charts else [],
        )
    if template == "Incident report":
        incidents = q(db.APP_SQL["incidents_list"])
        if incidents.empty:
            st.info("There are no incidents yet.")
            return None, None
        options = {f"#{r.incident_id}: {r.description}": r.incident_id for r in incidents.itertuples()}
        incident_id = options[st.selectbox("Incident", list(options))]
        return f"Incident {incident_id} report", lambda: (db.incident_report_sections(incident_id), [])
    named = db.named_queries()
    options = {f"Query {n.query_id}: {n.title}": n for n in named.values()}
    chosen = options[st.selectbox("Named query from db/queries.sql", list(options))]
    params = ()
    if "%s" in chosen.sql:
        if "device_id" in chosen.sql:
            d = devices()
            names = {r.device_name: r.device_id for r in d.itertuples()}
            params = (names[st.selectbox("Device", list(names))],)
        else:
            ids = q(db.APP_SQL["incident_ids"]).incident_id.tolist()
            params = (st.selectbox("Incident ID", ids),)
    return f"Query {chosen.query_id} {chosen.title}", lambda: (
        [(chosen.title, chosen.sql, q(chosen.sql, params))], [])


def render():
    st.subheader("Report Center")
    st.caption("Reports are built from the same SQL the app shows elsewhere; each section carries its SQL.")
    template = st.radio("Report", TEMPLATES, horizontal=True)
    title, collect = _choose_sections(template)
    fmt = st.radio("Format", list(rx.FORMATS), horizontal=True)
    if collect is None:
        return
    if st.button("Generate report", type="primary"):
        raw_sections, charts = collect()
        if not raw_sections:
            st.warning("Pick at least one section.")
            return
        sections = [rx.Section(*s) for s in raw_sections]
        meta_row = q(db.REPORT_SQL["report_meta"]).iloc[0]
        meta = {"generated": meta_row.generated_at.strftime("%Y-%m-%d %H:%M %Z"),
                "database": meta_row.database, "user": meta_row.db_user, "sections": len(sections)}
        payload, file_name, mime = rx.build(fmt, title, sections, charts, meta)
        st.session_state["report_file"] = (payload, file_name, mime, sections)
    stored = st.session_state.get("report_file")
    if stored:
        payload, file_name, mime, sections = stored
        st.download_button(f"Download {file_name} ({len(payload) / 1024:.0f} KB)", payload, file_name, mime)
        st.markdown("**Preview**")
        for section in sections:
            with st.expander(f"{section.title} ({len(section.data)} rows)"):
                st.dataframe(rx.display_frame(section.data), use_container_width=True, hide_index=True)
                if section.sql:
                    st.code(section.sql, language="sql")
