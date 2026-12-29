"""Screen module for Analysis by time period: trends, top devices/models/operators, resources and dynamic queries."""
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from modules import data_access as db, theme
from modules.ui_common import period_picker, q, trend_bucket

RESOURCES = ["cpu_percent", "memory_percent", "latency_ms", "packet_loss_percent"]
SEVERITIES = ["CRITICAL", "WARNING", "INFO"]
STATUSES = ["OPEN", "ACKNOWLEDGED", "RESOLVED"]
STATUS_COLORS = {"OPEN": theme.RED, "ACKNOWLEDGED": theme.AMBER, "RESOLVED": theme.GREEN}


def _fmt_mttr(minutes):
    if minutes is None or minutes != minutes:
        return "--", ""
    val = float(minutes)
    if val >= 120:
        return f"{val / 60:.1f}", "h"
    return f"{val:.0f}", "min"


def _kpi_tiles(summary):
    total = int(summary.total_alerts)
    critical = int(summary.critical_alerts)
    warning = int(summary.warning_alerts)
    open_n = int(summary.open_alerts)
    sla = int(summary.sla_breaches)
    inc_open = int(summary.incidents_opened)
    inc_res = int(summary.incidents_resolved)
    mttr, mttr_unit = _fmt_mttr(summary.avg_resolution_minutes)

    tiles = [
        theme.tile("Alerts in period", "alert", total, "",
                   f"{critical} critical · {warning} warning · {open_n} open",
                   theme.RED if critical else theme.AMBER),
        theme.tile("Incidents", "incident", inc_open, "",
                   f"{inc_res} resolved · {int(summary.grouped_alerts)} alerts assigned", theme.CYAN),
        theme.tile("MTTR", "clock", mttr, mttr_unit,
                   f"Avg resolution across {inc_res} resolved incidents", theme.VIOLET),
        theme.tile("SLA breaches", "timer", sla, "",
                   "Still open past target in alert_sla",
                   theme.RED if sla else theme.GREEN),
    ]
    st.html(f'<div class="nc-tiles" style="grid-template-columns:repeat(4,1fr);margin:10px 0 14px">{"".join(tiles)}</div>')


def _overview_tab(start_ts, end_ts, period_label):
    bucket = trend_bucket(start_ts, end_ts)
    with st.container(border=True):
        st.html(theme.card_head(
            f"Alert trend ({period_label})",
            f"Alerts grouped by {bucket}, split by severity",
            f"date_trunc('{bucket}')",
        ))
        trend = q(db.ANALYSIS_SQL["period_trend"], (bucket, start_ts, end_ts))
        if trend.empty:
            st.info("No alerts in this period.")
        else:
            fig = px.bar(
                trend, x="bucket", y="alerts", color="severity",
                color_discrete_map=theme.SEVERITY_COLORS,
                category_orders={"severity": SEVERITIES},
            )
            st.plotly_chart(theme.style_figure(fig, 300), width="stretch")

    c1, c2 = st.columns(2)
    with c1, st.container(border=True):
        st.html(theme.card_head("Severity breakdown", "Share of alerts by severity", "GROUP BY severity"))
        sev = q(db.ANALYSIS_SQL["period_severity_counts"], (start_ts, end_ts))
        if sev.empty:
            st.caption("No alerts in this period.")
        else:
            fig = px.pie(sev, names="severity", values="alerts", hole=0.55,
                         color="severity", color_discrete_map=theme.SEVERITY_COLORS)
            fig.update_traces(textinfo="label+value", sort=False,
                              hovertemplate="%{label}: %{value} alerts (%{percent})<extra></extra>")
            st.plotly_chart(theme.style_figure(fig, 260), width="stretch")

    with c2, st.container(border=True):
        st.html(theme.card_head("Status breakdown", "Current state of alerts raised in this period", "GROUP BY alert_status"))
        status_df = q(db.ANALYSIS_SQL["period_status_counts"], (start_ts, end_ts))
        if status_df.empty:
            st.caption("No alerts in this period.")
        else:
            fig = px.pie(status_df, names="alert_status", values="alerts", hole=0.55,
                         color="alert_status", color_discrete_map=STATUS_COLORS)
            fig.update_traces(textinfo="label+value", sort=False,
                              hovertemplate="%{label}: %{value} alerts (%{percent})<extra></extra>")
            st.plotly_chart(theme.style_figure(fig, 260), width="stretch")

    with st.container(border=True):
        st.html(theme.card_head("Resolution time by priority", "Average and worst-case minutes to resolve incidents opened in this period", "incident"))
        res_df = q(db.ANALYSIS_SQL["period_resolution_by_priority"], (start_ts, end_ts))
        if res_df.empty:
            st.caption("No incidents in this period.")
        else:
            st.dataframe(res_df, width="stretch", hide_index=True)


def _devices_models_tab(start_ts, end_ts):
    top_devices = q(db.ANALYSIS_SQL["period_top_devices"], (start_ts, end_ts))
    top_models = q(db.ANALYSIS_SQL["period_top_models"], (start_ts, end_ts))
    top_operators = q(db.ANALYSIS_SQL["period_top_operators"], (start_ts, end_ts))

    c1, c2 = st.columns(2)
    with c1, st.container(border=True):
        st.html(theme.card_head("Devices with most alerts", "Ranked by alert volume in the selected period", "alert ⋈ metric ⋈ device"))
        if top_devices.empty:
            st.info("No alerts in this period.")
        else:
            chart_df = top_devices.head(10).sort_values("total_alerts")
            fig = px.bar(chart_df, x="total_alerts", y="device_name", orientation="h",
                         color="critical_alerts", color_continuous_scale=["#06b6d4", "#ef4444"],
                         hover_data=["vendor", "model", "site", "warning_alerts"])
            fig = theme.style_figure(fig, 320)
            fig.update_layout(margin=dict(l=110), coloraxis_colorbar_title="Critical")
            st.plotly_chart(fig, width="stretch")

    with c2, st.container(border=True):
        st.html(theme.card_head("Models / vendors with most alerts", "Total alerts and average alerts per device", "device_profile"))
        if top_models.empty:
            st.info("No alerts in this period.")
        else:
            model_df = top_models.copy()
            model_df["label"] = model_df["vendor"] + " " + model_df["model"]
            chart_df = model_df.sort_values("total_alerts")
            fig = px.bar(chart_df, x="total_alerts", y="label", orientation="h",
                         color="alerts_per_device", color_continuous_scale=["#8b5cf6", "#f59e0b"],
                         hover_data=["device_count", "critical_alerts", "warning_alerts"])
            fig = theme.style_figure(fig, 320)
            fig.update_layout(margin=dict(l=140), coloraxis_colorbar_title="Per device")
            st.plotly_chart(fig, width="stretch")

    with st.container(border=True):
        st.html(theme.card_head("Device ranking table", "Full breakdown including vendor, model, site and share %"))
        if top_devices.empty:
            st.caption("No alerts in this period.")
        else:
            st.dataframe(top_devices, width="stretch", hide_index=True)

    with st.container(border=True):
        st.html(theme.card_head("Model / vendor ranking table", "Normalized by device count so multi-device models compare fairly"))
        if top_models.empty:
            st.caption("No alerts in this period.")
        else:
            st.dataframe(top_models, width="stretch", hide_index=True)

    with st.container(border=True):
        st.html(theme.card_head("IT operators handling incidents", "Incidents and alerts handled by each operator in the selected period", "incident_owner ⋈ app_user"))
        if top_operators.empty:
            st.caption("No incidents in this period.")
        else:
            lcol, rcol = st.columns([1.2, 1.8])
            with lcol:
                op_chart = top_operators.sort_values("incidents_handled")
                fig = px.bar(op_chart, x="incidents_handled", y="operator_name", orientation="h",
                             color_discrete_sequence=[theme.CYAN],
                             hover_data=["alerts_handled", "incidents_resolved", "avg_resolution_minutes"])
                fig = theme.style_figure(fig, 240)
                fig.update_layout(margin=dict(l=120))
                st.plotly_chart(fig, width="stretch")
            with rcol:
                st.dataframe(top_operators, width="stretch", hide_index=True)


def _resources_tab(start_ts, end_ts):
    resources = q(db.ANALYSIS_SQL["period_resources_thresholds"], (start_ts, end_ts))
    matrix = q(db.ANALYSIS_SQL["period_device_resource_matrix"], (start_ts, end_ts))

    c1, c2 = st.columns([1.2, 1.3])
    with c1, st.container(border=True):
        st.html(theme.card_head("Resources crossing thresholds most", "Warning vs critical threshold crossings per metric type", "monitoring_metric ⋈ alert"))
        if resources.empty or resources["threshold_crossings"].sum() == 0:
            st.info("No threshold crossings in this period.")
        else:
            melted = resources.melt(
                id_vars=["resource"],
                value_vars=["warning_crossings", "critical_crossings"],
                var_name="severity",
                value_name="crossings",
            )
            melted["severity"] = melted["severity"].map({"warning_crossings": "WARNING", "critical_crossings": "CRITICAL"})
            fig = px.bar(melted, x="resource", y="crossings", color="severity", barmode="stack",
                         color_discrete_map=theme.SEVERITY_COLORS)
            st.plotly_chart(theme.style_figure(fig, 300), width="stretch")

    with c2, st.container(border=True):
        st.html(theme.card_head("Device × resource heatmap", "Where threshold crossings cluster across devices and metrics", "pivot"))
        if matrix.empty:
            st.info("No threshold crossings in this period.")
        else:
            pivot = matrix.pivot_table(index="device_name", columns="resource",
                                       values="threshold_crossings", aggfunc="sum", fill_value=0)
            fig = go.Figure(data=go.Heatmap(
                z=pivot.values,
                x=pivot.columns.tolist(),
                y=pivot.index.tolist(),
                colorscale=[[0, "#0f1729" if theme.current_mode() == "Dark" else "#eef2f7"],
                            [0.4, theme.AMBER], [1.0, theme.RED]],
                hovertemplate="Device: %{y}<br>Resource: %{x}<br>Crossings: %{z}<extra></extra>",
            ))
            fig = theme.style_figure(fig, 300)
            fig.update_layout(margin=dict(l=110))
            st.plotly_chart(fig, width="stretch")

    with st.container(border=True):
        st.html(theme.card_head("Resource threshold summary", "Total readings, crossings, crossing rate %, max and average value"))
        if resources.empty:
            st.caption("No readings in this period.")
        else:
            st.dataframe(resources, width="stretch", hide_index=True)


def _dynamic_query_tab(start_ts, end_ts, period_label):
    with st.container(border=True):
        st.html(theme.card_head(
            f"Dynamic query ({period_label})",
            "Combine any filters for this time period; the parameterized SQL updates automatically.",
            "parameterized SQL",
        ))
        opts = q(db.ANALYSIS_SQL["filter_options"]).iloc[0]
        c1, c2, c3, c4, c5 = st.columns([1.4, 1.3, 1.2, 1.0, 0.8])
        sel_devices = c1.multiselect("Device", list(opts.devices or []), key="dq_devices")
        sel_models = c2.multiselect("Model", list(opts.models or []), key="dq_models")
        sel_resources = c3.multiselect("Resource", RESOURCES, key="dq_resources")
        sel_sev = c4.multiselect("Severity", SEVERITIES, key="dq_sev")
        sel_status = c5.multiselect("Status", STATUSES, key="dq_status")

        limit = st.slider("Max rows", min_value=50, max_value=2000, value=500, step=50, key="dq_limit")
        rendered_sql, df = db.query_period_alerts(
            start_ts, end_ts,
            devices=sel_devices,
            models=sel_models,
            resources=sel_resources,
            severities=sel_sev,
            statuses=sel_status,
            limit=limit,
        )
        m1, m2, m3 = st.columns(3)
        m1.metric("Matching rows", len(df))
        m2.metric("Critical", int((df["severity"] == "CRITICAL").sum()) if not df.empty else 0)
        m3.metric("Open", int((df["alert_status"] == "OPEN").sum()) if not df.empty else 0)

        if df.empty:
            st.info("No alerts match these filters in the selected period.")
        else:
            st.dataframe(
                df, width="stretch", hide_index=True,
                column_config={
                    "created_at": st.column_config.DatetimeColumn("Raised", format="DD MMM YYYY HH:mm"),
                    "incident_id": st.column_config.NumberColumn("Incident", format="%d"),
                },
            )
            st.download_button(
                "Download filtered results (CSV)",
                df.to_csv(index=False).encode("utf-8"),
                file_name="noc_dynamic_query_alerts.csv",
                mime="text/csv",
                icon=":material/download:",
            )
        with st.expander("View generated SQL"):
            st.code(rendered_sql, language="sql")


def render():
    period_label, start_ts, end_ts = period_picker(key_prefix="analysis", default="Last 30 days")
    st.caption(f"Window: **{start_ts.strftime('%d %b %Y %H:%M UTC')}** → **{end_ts.strftime('%d %b %Y %H:%M UTC')}**")

    summary = q(
        db.ANALYSIS_SQL["period_summary"],
        (start_ts, end_ts, start_ts, end_ts, start_ts, end_ts, start_ts, end_ts, start_ts, end_ts),
    ).iloc[0]
    _kpi_tiles(summary)

    tab_overview, tab_devices, tab_resources, tab_query = st.tabs([
        "Overview & Trend",
        "Devices, Models & Operators",
        "Resources & Thresholds",
        "Dynamic Query",
    ])
    with tab_overview:
        _overview_tab(start_ts, end_ts, period_label)
    with tab_devices:
        _devices_models_tab(start_ts, end_ts)
    with tab_resources:
        _resources_tab(start_ts, end_ts)
    with tab_query:
        _dynamic_query_tab(start_ts, end_ts, period_label)
