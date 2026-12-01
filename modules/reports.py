"""Screen module for Reports (SQL Explorer): one card per named query in db/queries.sql."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices


def _index_demo():
    """Show a plan that uses idx_metric_device_time next to the whole-table plan of Query 7."""
    demo = db.named_queries()[db.INDEX_DEMO_ID]
    st.markdown(f"**Index demo, Query {demo.query_id}: {demo.title}**")
    st.write(demo.explanation)
    st.code(demo.display_sql, language="sql")
    d = devices()
    if d.empty:
        return
    opts = {x.device_name: x.device_id for x in d.itertuples()}
    params = (opts[st.selectbox("Device", list(opts), key="index_demo_device")],)
    plan = db.explain_analyze(demo.sql, params)
    st.code(plan, language="text")
    if "idx_metric_device_time" in plan:
        st.success("This plan reads idx_metric_device_time (Index Scan), so it does not scan the whole table.")


def render():
    st.subheader("Named report queries")
    st.caption("Each card shows the SQL from db/queries.sql, a plain-English explanation and the live result.")
    for idx, report in enumerate(db.report_queries()):
        with st.expander(f"Query {report.query_id}: {report.title}", expanded=idx == 0):
            st.write(report.explanation)
            st.code(report.display_sql, language="sql")
            params = ()
            if "%s" in report.sql:
                ii = q(db.APP_SQL["incident_ids"])
                if ii.empty:
                    st.info("Create an incident first.")
                    continue
                params = (st.selectbox("Incident ID", ii.incident_id.tolist(), key=f"rid{idx}"),)
            try:
                st.dataframe(q(report.sql, params), use_container_width=True, hide_index=True)
                if report.query_id == db.EXPLAIN_REPORT_ID:
                    st.markdown("**EXPLAIN ANALYZE of this query**")
                    st.code(db.explain_analyze(report.sql, params), language="text")
                    st.caption("This query ranks every reading, so PostgreSQL usually reads the whole table and sorts it. "
                               "A lookup of one device's newest readings can use the index instead:")
                    _index_demo()
            except Exception as exc:
                err(exc)
