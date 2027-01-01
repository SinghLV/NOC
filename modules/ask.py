"""Screen module for Ask the NOC: plain-English questions translated into safe, read-only SQL."""
import plotly.express as px
import streamlit as st

from modules import data_access as db, nlq, theme
from modules.ui_common import err, q


def _load_catalog():
    """Fetch live device, model, vendor and site names so entity extraction adapts to new rows."""
    row = q(
        """SELECT
               ARRAY(SELECT DISTINCT device_name FROM network_device ORDER BY device_name) AS devices,
               ARRAY(SELECT DISTINCT model FROM device_profile ORDER BY model) AS models,
               ARRAY(SELECT DISTINCT vendor FROM device_profile ORDER BY vendor) AS vendors,
               ARRAY(SELECT DISTINCT site FROM device_profile ORDER BY site) AS sites"""
    ).iloc[0]
    return {
        "devices": list(row.devices or []),
        "models": list(row.models or []),
        "vendors": list(row.vendors or []),
        "sites": list(row.sites or []),
    }


def _entity_badges(entities):
    items = []
    if entities.get("time_label"):
        items.append(f"Window: **{entities['time_label']}**")
    for key, label in [
        ("severities", "Severity"),
        ("alert_statuses", "Alert status"),
        ("incident_statuses", "Incident status"),
        ("priorities", "Priority"),
        ("device_statuses", "Device status"),
        ("resources", "Resource"),
        ("devices", "Device"),
        ("models", "Model"),
        ("vendors", "Vendor"),
        ("sites", "Site"),
    ]:
        if entities.get(key):
            items.append(f"{label}: **{', '.join(entities[key])}**")
    if entities.get("limit"):
        items.append(f"Limit: **{entities['limit']}**")
    return " · ".join(items)


def _quick_chart(df, hint):
    if not hint or df.empty:
        return
    kind, x_col, y_col = hint
    if x_col not in df.columns or y_col not in df.columns:
        return
    try:
        if kind == "line":
            color_col = "severity" if "severity" in df.columns else None
            fig = px.line(
                df, x=x_col, y=y_col, color=color_col, markers=True,
                color_discrete_map=theme.SEVERITY_COLORS if color_col else None,
            )
        else:
            fig = px.bar(
                df, x=x_col, y=y_col,
                color="severity" if "severity" in df.columns else None,
                color_discrete_map=theme.SEVERITY_COLORS if "severity" in df.columns else None,
            )
        st.plotly_chart(theme.style_figure(fig, 280), width="stretch")
    except Exception:
        pass


def _run_question(question):
    catalog = _load_catalog()
    result = nlq.translate(question, catalog=catalog)
    st.session_state["ask_last_question"] = question
    st.session_state["ask_last_result"] = result

    history = st.session_state.setdefault("ask_history", [])
    if question not in history:
        history.insert(0, question)
        del history[8:]


def render():
    st.caption(
        "Powered by a local rule-based NLP-to-SQL engine (no external API key required). "
        "Every generated statement is checked by `sql_guard` and executed inside a PostgreSQL read-only transaction."
    )

    with st.form("ask_noc_form", border=True):
        default_q = st.session_state.get("ask_prefill", "")
        question = st.text_input(
            "Ask a question in plain English",
            value=default_q,
            placeholder="e.g. Which devices had the most critical alerts in the last 30 days?",
            key="ask_input",
        )
        c1, c2 = st.columns([4, 1])
        c1.caption("Supports: alerts, SLA breaches, top devices/models/operators, threshold crossings, trends, incidents, devices & metrics.")
        submitted = c2.form_submit_button("Ask", type="primary", width="stretch")

    st.markdown("**Try an example**")
    picked = st.pills(
        "Examples",
        nlq.EXAMPLE_QUESTIONS,
        selection_mode="single",
        label_visibility="collapsed",
        key="ask_examples",
    )
    if picked and picked != st.session_state.get("ask_last_pill"):
        st.session_state["ask_last_pill"] = picked
        st.session_state["ask_prefill"] = picked
        _run_question(picked)
        st.rerun()

    if submitted:
        st.session_state["ask_prefill"] = question
        _run_question(question)

    result = st.session_state.get("ask_last_result")
    asked = st.session_state.get("ask_last_question")
    if not result:
        return

    with st.container(border=True):
        st.html(theme.card_head(
            f"Question: {asked}",
            result.explanation,
            f"intent: {result.intent} · {int(result.confidence * 100)}%",
        ))
        if result.intent == "unmatched":
            st.warning(result.explanation)
            return

        badges = _entity_badges(result.entities)
        if badges:
            st.markdown(f":material/psychology: **Extracted entities:** {badges}")

        try:
            with db.readonly_cursor() as cur:
                rendered_sql = cur.mogrify(result.sql, result.params).decode()
                cur.execute(result.sql, result.params)
                df = db.frame(cur, 1000)
        except Exception as exc:
            err(exc)
            return

        m1, m2, m3 = st.columns(3)
        m1.metric("Rows returned", len(df))
        m2.metric("Detected intent", result.intent.replace("_", " ").title())
        m3.metric("Confidence", f"{int(result.confidence * 100)}%")

        if result.chart_hint and not df.empty:
            _quick_chart(df, result.chart_hint)

        if df.empty:
            st.info("No rows matched this question in the selected time window. Try broadening the period (e.g. 'last 12 months' or 'all time').")
        else:
            st.dataframe(df, width="stretch", hide_index=True)
            st.download_button(
                "Download results (CSV)",
                df.to_csv(index=False).encode("utf-8"),
                file_name="ask_the_noc_results.csv",
                mime="text/csv",
                icon=":material/download:",
            )

        with st.expander("View safe read-only SQL"):
            st.code(rendered_sql, language="sql")

    history = st.session_state.get("ask_history", [])
    if len(history) > 1:
        with st.expander("Recent questions in this session"):
            for item in history:
                st.write(f"- {item}")
