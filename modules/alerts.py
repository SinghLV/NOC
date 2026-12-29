"""Screen module for Alerts: click a chart slice to filter, select rows, then acknowledge or group into an incident."""
import plotly.express as px
import streamlit as st
from modules import auth, data_access as db, theme, validation as check
from modules.ui_common import q, err

PERIODS = {"Last 24 hours": 1, "Last 7 days": 7, "Last 30 days": 30, "Last 12 months": 365}
STATUS_COLORS = {"OPEN": theme.RED, "ACKNOWLEDGED": theme.AMBER, "RESOLVED": theme.GREEN}
FILTERS = ("severity", "alert_status", "device_name")


def _reset_filters():
    st.session_state["alert_chart_round"] = st.session_state.get("alert_chart_round", 0) + 1


def _clicked(event, labels):
    """The labels of the slices or bars clicked in a chart, in its own order."""
    points = (event or {}).get("selection", {}).get("points", []) if event else []
    picked = []
    for point in points:
        index = point.get("point_index", point.get("point_number"))
        if index is not None and 0 <= index < len(labels):
            picked.append(labels[index])
    return picked


def _slice_chips(counts, column, key):
    """Clickable chips under a chart, one per slice with its count; clicking one filters the table."""
    labels = counts[column].tolist()
    names = {f"{label} · {int(n)}": label for label, n in zip(labels, counts["alerts"])}
    chosen = st.pills(column, list(names), selection_mode="multi", key=key, label_visibility="collapsed")
    return [names[c] for c in chosen or []]


def _pie(counts, column, colors, title, key):
    fig = px.pie(counts, names=column, values="alerts", hole=0.55, color=column, color_discrete_map=colors)
    fig.update_traces(textinfo="value", sort=False, hovertemplate="%{label}: %{value} alerts<extra></extra>")
    fig = theme.style_figure(fig, 230)
    fig.update_layout(title=dict(text=title, x=0, font=dict(size=13)), margin=dict(t=36, b=4, l=4, r=4))
    return st.plotly_chart(fig, width="stretch", on_select="rerun", selection_mode="points", key=key)


def _charts(alerts):
    """Three clickable charts; returns the filters picked by clicking them."""
    round_key = st.session_state.get("alert_chart_round", 0)
    c1, c2, c3 = st.columns([1, 1, 1.4])
    picked = {}
    with c1, st.container(border=True):
        counts = alerts.groupby("severity").size().reindex(["CRITICAL", "WARNING", "INFO"]).dropna().reset_index(name="alerts")
        picked["severity"] = _clicked(_pie(counts, "severity", theme.SEVERITY_COLORS, "Severity", f"sev{round_key}"),
                                      counts["severity"].tolist()) + _slice_chips(counts, "severity", f"sevc{round_key}")
    with c2, st.container(border=True):
        counts = alerts.groupby("alert_status").size().reindex(list(STATUS_COLORS)).dropna().reset_index(name="alerts")
        picked["alert_status"] = _clicked(_pie(counts, "alert_status", STATUS_COLORS, "Status", f"status{round_key}"),
                                          counts["alert_status"].tolist()) + _slice_chips(counts, "alert_status", f"statusc{round_key}")
    with c3, st.container(border=True):
        counts = alerts.groupby("device_name").size().sort_values().tail(10).reset_index(name="alerts")
        fig = px.bar(counts, x="alerts", y="device_name", orientation="h")
        fig.update_traces(hovertemplate="%{y}: %{x} alerts<extra></extra>")
        fig = theme.style_figure(fig, 230)
        fig.update_layout(title=dict(text="Devices with most alerts", x=0, font=dict(size=13)), margin=dict(t=36, b=4, l=4, r=4))
        event = st.plotly_chart(fig, width="stretch", on_select="rerun", selection_mode="points", key=f"dev{round_key}")
        picked["device_name"] = _clicked(event, counts["device_name"].tolist()) + _slice_chips(
            counts.iloc[::-1], "device_name", f"devc{round_key}")
    return picked


def _actions(chosen):
    """Operator actions on the selected rows: acknowledge, open an incident, or attach to an open one."""
    user = auth.current_user()
    open_ids = chosen.loc[chosen.alert_status == "OPEN", "alert_id"].tolist()
    free_ids = chosen.loc[chosen.incident_id.isna(), "alert_id"].tolist()
    st.caption(f"{len(chosen)} selected · {len(open_ids)} open · {len(free_ids)} not yet in an incident")
    c1, c2, c3 = st.columns(3)
    with c1, st.container(border=True):
        st.markdown("**Acknowledge**")
        st.caption("Stops the SLA clock for the selected open alerts.")
        if st.button("Acknowledge selected", disabled=not open_ids, width="stretch"):
            try:
                db.execute(db.APP_SQL["alerts_acknowledge"], (open_ids,))
                st.rerun()
            except Exception as exc:
                err(exc)
    with c2, st.container(border=True):
        st.markdown("**New incident**")
        with st.form("new_incident", border=False):
            desc = st.text_input("Description", max_chars=255, placeholder="e.g. Core uplink congestion")
            priority = st.selectbox("Priority", ["LOW", "MEDIUM", "HIGH", "CRITICAL"], index=2)
            if st.form_submit_button("Create incident", disabled=not free_ids, width="stretch"):
                problem = check.text(desc, "Description", 5, 255)
                if problem:
                    st.error(problem)
                else:
                    try:
                        new_id = db.create_incident_for_alerts(desc.strip(), priority, free_ids, owner_id=user["user_id"])
                        st.success(f"Created incident #{new_id}; you are handling it.")
                    except Exception as exc:
                        err(exc)
    with c3, st.container(border=True):
        st.markdown("**Attach to an open incident**")
        active = q(db.APP_SQL["active_incidents"])
        if active.empty:
            st.caption("No open incidents.")
        else:
            options = {f"#{x.incident_id}: {x.description}": x.incident_id for x in active.itertuples()}
            target = st.selectbox("Incident", list(options))
            if st.button("Attach selected", disabled=not free_ids, width="stretch"):
                try:
                    db.create_incident_for_alerts("", "LOW", free_ids, options[target])
                    st.rerun()
                except Exception as exc:
                    err(exc)


def render():
    breaches = q(db.APP_SQL["sla_breaches"])
    if not breaches.empty:
        with st.expander(f":red[●] {len(breaches)} alerts are past their response time (SLA)"):
            st.caption("Open alerts nobody acknowledged within the target for their severity (alert_sla: critical "
                       "15 min, warning 60 min, info 4 h). Acknowledge them below to stop their clock.")
            st.dataframe(breaches, width="stretch", hide_index=True)

    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    period = c1.segmented_control("Period", list(PERIODS), default="Last 7 days", key="alert_period") or "Last 7 days"
    c2.button("Clear chart filters", icon=":material/filter_alt_off:", on_click=_reset_filters, width="stretch")
    alerts = q(db.APP_SQL["alerts_in_period"], (PERIODS[period],))
    if alerts.empty:
        st.info("No alerts in this period.")
        return
    picked = _charts(alerts)
    shown = alerts
    for column in FILTERS:
        if picked.get(column):
            shown = shown[shown[column].isin(picked[column])]
    chips = [", ".join(sorted(set(v))) for v in picked.values() if v]
    st.caption(("Filtered by " + " and ".join(chips) + ": " if chips else "Click a chip under a chart to filter. ")
               + f"{len(shown)} of {len(alerts)} alerts" + (" · tick rows to act on them" if auth.can_edit() else ""))
    shown = shown.reset_index(drop=True)
    table = st.dataframe(shown, width="stretch", hide_index=True, key="alert_table",
                         on_select="rerun" if auth.can_edit() else "ignore", selection_mode="multi-row",
                         column_config={"created_at": st.column_config.DatetimeColumn("Raised", format="DD MMM HH:mm"),
                                        "incident_id": st.column_config.NumberColumn("Incident", format="%d")})
    if auth.can_edit():
        rows = table.selection.rows if table else []
        if rows:
            _actions(shown.iloc[rows])
        else:
            st.caption("Select one or more rows to acknowledge them or group them into an incident.")

