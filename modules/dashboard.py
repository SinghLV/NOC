"""Screen module for the Dashboard: status line, network health ring, telemetry tiles, incident pipeline and live panels."""
from datetime import datetime

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from modules import data_access as db, simulator, theme
from modules.ui_common import q

LIFECYCLE = [("OPEN", theme.AMBER), ("IN_PROGRESS", theme.CYAN), ("RESOLVED", theme.GREEN), ("CLOSED", theme.VIOLET)]


def _pct(part, whole):
    return 100.0 * part / whole if whole else 0.0


def _status_line(s):
    """The most important thing to know right now: stale data, open critical alerts, or all clear."""
    updated = f"updated {datetime.now():%H:%M:%S}"
    hours = s.hours_since_reading
    if hours is None or hours != hours:
        return theme.alert_line("info", "No telemetry yet", "Run python db/seed.py to load the sample network.", updated)
    if hours > 6:
        return theme.alert_line("warn", "Telemetry is out of date",
                                f"The newest reading is {hours:.0f} hours old, so the 48-hour charts may be empty. "
                                "Run python db/seed.py to load fresh readings.", updated)
    if s.open_critical:
        oldest = q(db.APP_SQL["dashboard_oldest_critical"]).iloc[0]
        return theme.alert_line("bad", f"{int(s.open_critical)} critical alert{'s' if s.open_critical > 1 else ''} need attention",
                                f"Oldest: {oldest.metric_type} {oldest.metric_value} on {oldest.device_name} since "
                                f"{oldest.created_at:%d %b %H:%M}. Group related alerts into an incident on the Alerts page.",
                                updated)
    return theme.alert_line("ok", "All systems nominal", "No critical alerts are open.", updated)


def _hero(s):
    devices, alerts = int(s.devices), int(s.alerts)
    health = theme.health_panel(
        _pct(s.devices_up, devices),
        [(_pct(s.devices_up, devices), theme.GREEN), (_pct(s.devices_degraded, devices), theme.AMBER),
         (_pct(s.devices_maintenance, devices), theme.SLATE), (_pct(s.devices_down, devices), theme.RED)],
        [("Up", int(s.devices_up), "ok"), ("Degraded", int(s.devices_degraded), "warn"),
         ("Maintenance", int(s.devices_maintenance), "idle"), ("Down", int(s.devices_down), "bad")])
    minutes = s.avg_resolution_minutes
    if minutes is None or minutes != minutes:
        resolution, unit = "--", ""
    elif minutes >= 120:
        resolution, unit = f"{minutes / 60:.1f}", "h"
    else:
        resolution, unit = f"{minutes:.0f}", "min"
    open_alerts = int(s.open_critical + s.open_warning + s.open_info)
    tiles = [
        theme.tile("Open alerts", "alert", open_alerts, f"/ {alerts}",
                   f"{int(s.open_critical)} critical · {int(s.open_warning)} warning",
                   theme.RED if s.open_critical else theme.AMBER),
        theme.tile("Open incidents", "incident", int(s.open_incidents), f"/ {int(s.incidents)}",
                   f"{int(s.resolved_incidents)} resolved · {alerts - int(s.grouped_alerts)} alerts unassigned", theme.CYAN),
        theme.tile("MTTR", "clock", resolution, unit,
                   f"Mean time to resolve, over {int(s.resolved_incidents)} resolved incidents", theme.VIOLET),
        theme.tile("SLA breaches", "timer", int(s.sla_breaches), "",
                   f"{int(s.critical_breaches)} critical · open past their response time in alert_sla",
                   theme.RED if s.sla_breaches else theme.GREEN),
    ]
    return theme.hero(health, tiles)


def _pipeline(s):
    counts = q(db.APP_SQL["dashboard_incident_status_counts"]).set_index("incident_status")["n"]
    steps = [(status.replace("_", " "), int(counts.get(status, 0)), color) for status, color in LIFECYCLE]
    grouped = _pct(s.grouped_alerts, s.alerts)
    return theme.pipeline(steps, "Alerts grouped", f"{grouped:.1f}%", grouped,
                          f"{int(s.grouped_alerts)} of {int(s.alerts)} alerts belong to an incident")


def _alerts_over_time():
    with st.container(border=True):
        st.html(theme.card_head("Alert activity", "Trigger-raised alerts per hour, last 48 hours", "trg_metric_raises_alert"))
        trend = q(db.APP_SQL["dashboard_alerts_by_hour"])
        if trend.empty:
            st.info("No alerts in the last 48 hours. Run python db/seed.py to refresh the sample data.")
            return
        fig = px.bar(trend, x="hour", y="alerts", color="severity", color_discrete_map=theme.SEVERITY_COLORS)
        st.plotly_chart(theme.style_figure(fig, 320), use_container_width=True)


def _alert_feed():
    with st.container(border=True):
        st.html(theme.card_head("Live alert feed", "Newest alerts, raised by the trigger from metric readings", "alert ⋈ metric ⋈ device"))
        feed = q(db.APP_SQL["dashboard_alert_feed"])
        rows = [(r.severity, f"{r.created_at:%d %b %H:%M}", r.device_name, f"{r.metric_type} = {r.metric_value}", r.alert_status)
                for r in feed.itertuples()]
        st.html(theme.alert_feed(rows) if rows else '<div class="nc-card-sub">No alerts yet.</div>')


def _latest_cpu():
    with st.container(border=True):
        st.html(theme.card_head("CPU load by device", "Newest cpu_percent reading; dashed lines mark the 80 % and 90 % "
                                "trigger thresholds", "DISTINCT ON"))
        cpu = q(db.APP_SQL["dashboard_latest_cpu"])
        cpu["metric_value"] = cpu["metric_value"].astype(float)
        colors = [theme.RED if v >= 90 else theme.AMBER if v >= 80 else theme.CYAN for v in cpu["metric_value"]]
        fig = go.Figure(go.Bar(x=cpu["device_name"], y=cpu["metric_value"], marker_color=colors,
                               hovertemplate="%{x}: %{y:.1f} %<extra></extra>"))
        for level, color in ((80, theme.AMBER), (90, theme.RED)):
            fig.add_hline(y=level, line_dash="dash", line_color=color, line_width=1)
        fig.update_yaxes(range=[0, 100])
        st.plotly_chart(theme.style_figure(fig), use_container_width=True)


def _top_devices_and_incidents():
    with st.container(border=True):
        st.html(theme.card_head("Noisiest devices", "Alerts reached through each device's readings", "v_device_alert_counts"))
        top = q(db.APP_SQL["dashboard_top_alert_devices"]).sort_values("alert_count")
        fig = px.bar(top, x="alert_count", y="device_name", orientation="h", color_discrete_sequence=[theme.VIOLET])
        st.plotly_chart(theme.style_figure(fig, 170).update_layout(margin=dict(l=100)), use_container_width=True)
        st.html(theme.card_head("Open incidents", "", "v_open_incidents"))
        incidents = q(db.APP_SQL["dashboard_open_incident_list"])
        if incidents.empty:
            st.caption("No open incidents.")
        else:
            st.dataframe(incidents, use_container_width=True, hide_index=True)


def render():
    # While live telemetry is on, the whole dashboard redraws itself every few seconds, like a NOC wall screen.
    live = bool(st.session_state.get("live"))
    st.fragment(_panels, run_every=simulator.TICK_SECONDS if live else None)()


def _purpose(s):
    """The four questions the NOC database exists to answer, each answered live and linked to its screen."""
    types = q(db.APP_SQL["dashboard_device_types"])
    mix = " · ".join(f"{int(r.n)} {r.device_type.lower()}{'s' if r.n > 1 else ''}" for r in types.itertuples())
    hours = s.hours_since_reading
    newest = "no readings yet" if hours != hours or hours is None else (
        f"newest {max(1, round(hours * 60))} min ago" if hours < 1 else f"newest {hours:.0f} h ago")
    open_alerts = int(s.open_critical + s.open_warning + s.open_info)
    cards = [
        ("What devices are present?", int(s.devices), "devices",
         f"{mix} · {int(s.interfaces)} interfaces · {int(s.ips)} IP addresses", [("devices", "Devices")]),
        ("How are they connected?", int(s.links), "links",
         f"{int(s.vlans)} VLANs on {int(s.link_vlans)} link-VLAN pairs · {int(s.links_not_up)} links not UP",
         [("links", "Links & VLANs")]),
        ("How are they performing?", int(s.readings_24h), "readings in 24 h",
         f"{newest} · {int(s.devices_degraded)} degraded · {int(s.devices_down)} down", [("metrics", "Metrics")]),
        ("When a problem occurs, what alert was raised and who is handling it?", open_alerts, "open alerts",
         f"{int(s.open_incidents)} incidents being worked · {int(s.alerts - s.grouped_alerts)} alerts not yet in an incident",
         [("alerts", "Alerts"), ("incidents", "Incidents")]),
    ]
    pages = st.session_state.get("page_by_url", {})
    for number, (col, (text, value, suffix, detail, links)) in enumerate(zip(st.columns(4), cards), 1):
        with col.container(border=True):
            st.html(theme.question(number, text, value, suffix, detail))
            with st.container(horizontal=True):
                for url, label in links:
                    if url in pages:
                        st.page_link(pages[url], label=label, icon=":material/arrow_forward:")
    st.html(theme.trace_chain(
        [("devices", int(s.devices)), ("metric readings", int(s.readings)), ("alerts", int(s.alerts)),
         ("incidents", int(s.incidents))],
        "Every incident can be followed back to the alerts, readings and devices behind it through foreign keys "
        "(Query 10 on the Reports screen)."))


def _panels():
    s = q(db.APP_SQL["dashboard_summary"]).iloc[0]
    _purpose(s)
    st.html(_status_line(s))
    st.html(_hero(s))
    st.html(_pipeline(s))
    left, right = st.columns([3, 2])
    with left:
        _alerts_over_time()
    with right:
        _alert_feed()
    left, right = st.columns([3, 2])
    with left:
        _latest_cpu()
    with right:
        _top_devices_and_incidents()
