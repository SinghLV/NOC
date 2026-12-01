"""Screen module for dynamic querying: Query Builder, read-only SQL Console and Sandbox mode."""
import psycopg2
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, chart_switcher

SANDBOX_EXAMPLES = {
    "A reading over the threshold raises an alert": (
        "INSERT INTO monitoring_metric (device_id, metric_type, metric_value) VALUES (1, 'cpu_percent', 97);\n"
        "SELECT alert_id, severity, message, alert_status FROM alert ORDER BY alert_id DESC LIMIT 1;"),
    "Resolving an incident resolves its alerts and writes the ledger": (
        "UPDATE incident SET incident_status = 'RESOLVED'\n"
        "WHERE incident_id = (SELECT MIN(incident_id) FROM incident WHERE incident_status IN ('OPEN', 'IN_PROGRESS'));\n"
        "SELECT incident_id, incident_status, resolved_at FROM incident ORDER BY incident_id;\n"
        "SELECT audit_id, entity_type, entity_id, action, old_value, new_value FROM audit_log ORDER BY audit_id DESC LIMIT 6;"),
    "Delete every link-VLAN assignment": (
        "DELETE FROM link_vlan;\n"
        "SELECT COUNT(*) AS link_vlan_rows_left FROM link_vlan;"),
    "A constraint error stops the script": (
        "INSERT INTO vlan (vlan_name, vlan_number) VALUES ('lab', 77);\n"
        "INSERT INTO vlan (vlan_name, vlan_number) VALUES ('duplicate', 77);\n"
        "SELECT * FROM vlan ORDER BY vlan_number;"),
}
CONSOLE_EXAMPLE = "SELECT d.device_name, COUNT(a.alert_id) AS alerts\nFROM network_device d\nLEFT JOIN monitoring_metric m USING (device_id)\nLEFT JOIN alert a USING (metric_id)\nGROUP BY d.device_name\nORDER BY alerts DESC;"


def _builder():
    st.caption("Pick a table and options; the app composes SQL with psycopg2.sql. Names are checked against "
               "information_schema and quoted, values are bound parameters, and the query runs read-only.")
    source = st.selectbox("Table or view", db.BUILDER_SOURCES, key="b_source")
    names = db.builder_columns(source).column_name.tolist()
    k = f"b_{source}"
    columns = st.multiselect("Columns (none = all)", names, key=f"{k}_cols")

    filters = []
    for i in range(int(st.number_input("Filters", 0, 4, 0, key=f"{k}_nf"))):
        c1, c2, c3 = st.columns([2, 1, 2])
        column = c1.selectbox("Column", names, key=f"{k}_fc{i}")
        operator = c2.selectbox("Operator", list(db.BUILDER_OPERATORS), key=f"{k}_fo{i}")
        no_value = operator in ("is empty", "is not empty")
        help_text = "Comma-separated values" if operator == "in list" else None
        value = c3.text_input("Value", key=f"{k}_fv{i}", disabled=no_value, help=help_text)
        filters.append((column, operator, value))

    c1, c2, c3 = st.columns(3)
    group_by = c1.multiselect("Group by", names, key=f"{k}_gb")
    func = c2.selectbox("Aggregate", ["(none)"] + db.BUILDER_AGGREGATES, key=f"{k}_agg")
    agg_column = c3.selectbox("of column", ["*"] + names, key=f"{k}_aggc", disabled=func == "(none)")
    aggregate = None if func == "(none)" else (func, None if agg_column == "*" else agg_column)

    output = (list(group_by) if (group_by or aggregate) else (columns or names))
    if aggregate:
        output.append(db.aggregate_alias(*aggregate))
    c1, c2, c3 = st.columns(3)
    order_by = c1.selectbox("Order by", ["(none)"] + output, key=f"{k}_ob")
    descending = c2.checkbox("Descending", key=f"{k}_desc")
    limit = c3.number_input("Limit", 1, 10000, 100, key=f"{k}_lim")

    try:
        query_sql, params = db.build_query(source, names, columns, filters, group_by, aggregate,
                                           None if order_by == "(none)" else order_by, descending, limit)
        text, df = db.run_builder(query_sql, params)
    except ValueError as exc:
        st.warning(str(exc))
        return
    except psycopg2.Error as exc:
        err(exc)
        return
    st.markdown("**Generated SQL** (parameters shown filled in)")
    st.code(text, language="sql")
    st.dataframe(df, use_container_width=True, hide_index=True)
    with st.expander("Chart this result"):
        chart_switcher(df, "builder")
    with st.form("builder_save"):
        name = st.text_input("Save this query for the SQL Console as")
        if st.form_submit_button("Save query") and name.strip():
            try:
                db.execute(db.ADDON_SQL["saved_query_upsert"], (name.strip(), text))
                st.success(f"Saved as '{name.strip()}'.")
            except psycopg2.Error as exc:
                err(exc)


def _console():
    role = db.run_console("SELECT current_user AS role, current_setting('transaction_read_only') AS read_only")[0]
    st.caption(f"Read-only console: runs as **{role.role[0]}** in a transaction with read_only = "
               f"**{role.read_only[0]}**, a 5 second timeout and a 1000-row cap. One statement at a time; "
               "SELECT, WITH, EXPLAIN, VALUES, TABLE and SHOW only.")
    st.session_state.setdefault("console_sql", CONSOLE_EXAMPLE)
    saved = q(db.ADDON_SQL["saved_query_list"])
    examples = {f"Query {n.query_id}: {n.title}": n.display_sql for n in db.named_queries().values() if "%s" not in n.sql}
    examples.update({f"Saved: {r.query_name}": r.query_text for r in saved.itertuples()})
    c1, c2 = st.columns([4, 1])
    pick = c1.selectbox("Load a named or saved query", list(examples), key="console_pick")
    c2.button("Load", on_click=lambda: st.session_state.update(console_sql=examples[pick]), use_container_width=True)
    text = st.text_area("SQL", key="console_sql", height=200)
    c1, c2, _ = st.columns([1, 1, 4])
    if c1.button("Run", type="primary"):
        try:
            df, truncated = db.run_console(text)
            st.session_state["console_result"] = df
            if truncated:
                st.info("Showing the first 1000 rows.")
        except ValueError as exc:
            st.warning(str(exc))
        except psycopg2.Error as exc:
            err(exc)
    if c2.button("Explain plan"):
        try:
            st.code(db.explain_console(text), language="text")
        except ValueError as exc:
            st.warning(str(exc))
        except psycopg2.Error as exc:
            err(exc)
    result = st.session_state.get("console_result")
    if result is not None:
        st.dataframe(result, use_container_width=True, hide_index=True)
        with st.expander("Chart this result"):
            chart_switcher(result, "console")
    with st.expander("Save or delete saved queries"):
        with st.form("console_save"):
            name = st.text_input("Save the SQL above as")
            if st.form_submit_button("Save") and name.strip():
                db.execute(db.ADDON_SQL["saved_query_upsert"], (name.strip(), text))
                st.success(f"Saved '{name.strip()}'.")
        if not saved.empty:
            ids = {f"{r.query_name} (#{r.query_id})": r.query_id for r in saved.itertuples()}
            victim = st.selectbox("Saved query", list(ids), key="console_delete_pick")
            if st.button("Delete saved query"):
                db.execute(db.ADDON_SQL["saved_query_delete"], (ids[victim],))
                st.rerun()


def _sandbox():
    st.caption("Sandbox mode runs SELECT, INSERT, UPDATE and DELETE (up to 10 statements) in one transaction so "
               "triggers fire and you can see their effect, then always ROLLS BACK. Transaction control, COPY, DDL "
               "and server functions a rollback cannot undo are refused. Identity numbers used inside the sandbox "
               "are not reused afterwards (PostgreSQL sequences are not rolled back).")
    st.session_state.setdefault("sandbox_sql", list(SANDBOX_EXAMPLES.values())[0])
    c1, c2 = st.columns([4, 1])
    pick = c1.selectbox("Example", list(SANDBOX_EXAMPLES), key="sandbox_pick")
    c2.button("Load", key="sandbox_load", use_container_width=True,
              on_click=lambda: st.session_state.update(sandbox_sql=SANDBOX_EXAMPLES[pick]))
    text = st.text_area("Statements (separate with ;)", key="sandbox_sql", height=180)
    if not st.button("Run in sandbox (always rolled back)", type="primary"):
        return
    before = q(db.ADDON_SQL["table_counts"])
    try:
        steps, inside, after = db.run_sandbox(text)
    except ValueError as exc:
        st.warning(str(exc))
        return
    for number, step in enumerate(steps, 1):
        st.markdown(f"**Step {number}**")
        st.code(step.statement, language="sql")
        if step.error is not None:
            err(step.error)
            st.caption("The sandbox stopped at this statement.")
        elif step.result is not None:
            st.dataframe(step.result, use_container_width=True, hide_index=True)
        else:
            st.caption(f"{step.rowcount} row(s) affected inside the transaction.")
    counts = before.rename(columns={"row_count": "before"}).merge(
        inside.rename(columns={"row_count": "inside transaction"}), on="table_name").merge(
        after.rename(columns={"row_count": "after rollback"}), on="table_name")
    st.markdown("**Row counts: before, inside the transaction, after the rollback**")
    st.dataframe(counts, use_container_width=True, hide_index=True)
    if counts["before"].equals(counts["after rollback"]):
        st.success("Rolled back: every table has exactly the rows it had before.")
    else:
        st.warning("Counts differ from before, most likely because someone else changed data at the same time.")


def render():
    st.subheader("Query Builder and SQL Console")
    builder, console, sandbox = st.tabs(["Query Builder", "SQL Console (read-only)", "Sandbox mode"])
    with builder:
        _builder()
    with console:
        _console()
    with sandbox:
        _sandbox()
