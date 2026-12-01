"""Screen module for Links and VLANs."""
import streamlit as st
from modules import data_access as db
from modules.ui_common import q, err, devices
import networkx as nx
import plotly.graph_objects as go

def render():
    st.subheader("Links and VLANs"); d=devices(); vlans=q(db.APP_SQL['vlans_list']); names={x.device_id:x.device_name for x in d.itertuples()}
    if len(d)>=2:
        opts={x.device_name:x.device_id for x in d.itertuples()}
        with st.form("new_link"):
            src=st.selectbox("Source",list(opts)); dst=st.selectbox("Target",list(opts),index=1); bw=st.selectbox("Bandwidth Mbps",[100,1000,10000]); status=st.selectbox("Link status",["UP","DEGRADED","DOWN"])
            if st.form_submit_button("Create link"):
                try: db.execute(db.APP_SQL['link_create'],(opts[src],opts[dst],bw,status)); st.success("Link created.")
                except Exception as exc: err(exc)
    with st.expander("Add VLAN"):
        with st.form("new_vlan"):
            name=st.text_input("VLAN name"); number=st.number_input("VLAN number",1,4094,100)
            if st.form_submit_button("Add VLAN"):
                try: db.execute(db.APP_SQL['vlan_create'],(name,int(number))); st.success("VLAN added.")
                except Exception as exc: err(exc)
    links=q(db.APP_SQL['links_list'])
    if not links.empty and not vlans.empty:
        lo={f"Link #{x.link_id} ({names.get(x.source_device_id)} to {names.get(x.target_device_id)})":x.link_id for x in links.itertuples()}; vo={f"{x.vlan_name} ({x.vlan_number})":x.vlan_id for x in vlans.itertuples()}; c1,c2=st.columns(2)
        with c1:
            ll=st.selectbox("Link",list(lo)); vv=st.selectbox("VLAN",list(vo))
            if st.button("Assign VLAN"):
                try: db.execute(db.APP_SQL['link_vlan_create'],(lo[ll],vo[vv])); st.success("Assigned.")
                except Exception as exc: err(exc)
        with c2:
            pairs=q(db.APP_SQL['link_vlan_list'])
            if not pairs.empty:
                po={f"Link #{x.link_id} / {x.vlan_name}":(x.link_id,x.vlan_id) for x in pairs.itertuples()}; p=st.selectbox("Assignment",list(po))
                if st.button("Remove VLAN assignment"):
                    try: db.execute(db.APP_SQL['link_vlan_delete'],po[p]); st.success("Removed.")
                    except Exception as exc: err(exc)
    st.dataframe(q(db.APP_SQL['links_with_vlan_counts']),use_container_width=True,hide_index=True)
    if not links.empty:
        g=nx.Graph(); g.add_nodes_from(names.values())
        for x in links.itertuples(): g.add_edge(names[x.source_device_id],names[x.target_device_id],status=x.link_status,bw=x.bandwidth)
        pos=nx.spring_layout(g,seed=42); fig=go.Figure()
        for u,v,data in g.edges(data=True):
            color={"UP":"#22a06b","DEGRADED":"#e6a700","DOWN":"#d64545"}.get(data["status"],"#888"); fig.add_trace(go.Scatter(x=[pos[u][0],pos[v][0]],y=[pos[u][1],pos[v][1]],mode="lines",line=dict(color=color,width=2),text=f"{u} to {v}: {data['status']} / {data['bw']} Mbps",hoverinfo="text",showlegend=False))
        fig.add_trace(go.Scatter(x=[pos[n][0] for n in g.nodes],y=[pos[n][1] for n in g.nodes],mode="markers+text",text=list(g.nodes),textposition="top center",marker=dict(size=18),showlegend=False)); fig.update_layout(title="Topology · green UP / amber DEGRADED / red DOWN",showlegend=False); st.plotly_chart(fig,use_container_width=True)
