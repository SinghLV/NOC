"""Screen module for the rotatable 3D topology view."""
import networkx as nx
import plotly.graph_objects as go
import streamlit as st
from modules import data_access as db
from modules.ui_common import q

STATUS_COLORS = {"UP": "#22a06b", "DEGRADED": "#e6a700", "DOWN": "#d64545", "MAINTENANCE": "#8a94a6"}
TIER_HEIGHT = {"Router": 3, "Firewall": 2, "Distribution Switch": 1, "Access Switch": 0}


def _positions(nodes, links, layered):
    """3D coordinates: spread out by links, with height by network tier when layered."""
    graph = nx.Graph()
    graph.add_nodes_from(nodes["device_id"])
    graph.add_edges_from(zip(links["source_device_id"], links["target_device_id"]))
    if not layered:
        return {n: tuple(p) for n, p in nx.spring_layout(graph, dim=3, seed=42).items()}
    flat = nx.spring_layout(graph, seed=42)
    tiers = dict(zip(nodes["device_id"], nodes["device_type"].map(TIER_HEIGHT).fillna(1.5)))
    return {n: (flat[n][0], flat[n][1], tiers[n] / 1.5) for n in graph.nodes}


def render():
    st.subheader("3D Topology")
    nodes, links = q(db.ADDON_SQL["topology_nodes"]), q(db.ADDON_SQL["topology_links"])
    if nodes.empty:
        st.info("No devices yet.")
        return
    layered = st.radio("Layout", ["Layered by tier", "Force-directed"], horizontal=True) == "Layered by tier"
    pos = _positions(nodes, links, layered)
    names = dict(zip(nodes["device_id"], nodes["device_name"]))
    fig = go.Figure()

    for status, color in STATUS_COLORS.items():
        subset = links[links["link_status"] == status]
        if subset.empty:
            continue
        xs, ys, zs, mx, my, mz, hover = [], [], [], [], [], [], []
        for link in subset.itertuples():
            a, b = pos[link.source_device_id], pos[link.target_device_id]
            xs += [a[0], b[0], None]
            ys += [a[1], b[1], None]
            zs += [a[2], b[2], None]
            mx.append((a[0] + b[0]) / 2)
            my.append((a[1] + b[1]) / 2)
            mz.append((a[2] + b[2]) / 2)
            hover.append(f"Link #{link.link_id}: {names[link.source_device_id]} → {names[link.target_device_id]}"
                         f"<br>{link.link_status}, {link.bandwidth} Mbps<br>VLANs: {link.vlans}")
        fig.add_trace(go.Scatter3d(x=xs, y=ys, z=zs, mode="lines", line=dict(color=color, width=6),
                                   name=f"link {status}", hoverinfo="skip"))
        fig.add_trace(go.Scatter3d(x=mx, y=my, z=mz, mode="markers", marker=dict(size=3, color=color),
                                   text=hover, hoverinfo="text", showlegend=False))

    for status, group in nodes.groupby("status"):
        coords = [pos[d] for d in group["device_id"]]
        fig.add_trace(go.Scatter3d(
            x=[c[0] for c in coords], y=[c[1] for c in coords], z=[c[2] for c in coords],
            mode="markers+text", name=f"device {status}", text=group["device_name"], textposition="top center",
            marker=dict(size=(8 + 2 * group["alert_count"].clip(upper=6)).tolist(),
                        color=STATUS_COLORS.get(status, "#888"), line=dict(color="#1d2433", width=1)),
            hovertext=[f"{r.device_name} ({r.device_type})<br>{r.management_ip}<br>{r.status}, {r.alert_count} alerts"
                       for r in group.itertuples()],
            hoverinfo="text"))

    hidden = dict(showgrid=False, zeroline=False, showticklabels=False, title="")
    fig.update_layout(height=650, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h"),
                      scene=dict(xaxis=hidden, yaxis=hidden, zaxis=hidden, aspectmode="manual",
                                 aspectratio=dict(x=1.5, y=1.5, z=1.0),
                                 camera=dict(eye=dict(x=1.7, y=1.7, z=0.6))))  # side-on so the tiers read as layers
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Drag to rotate, scroll to zoom, hover a device or the middle of a link for details. "
               "Node size grows with the device's alert count. Layered view: routers on top, then firewalls, "
               "distribution and access switches.")
    st.dataframe(links, use_container_width=True, hide_index=True)
