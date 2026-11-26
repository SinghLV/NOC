"""Streamlit entry point for the NOC prototype."""
from pathlib import Path
import networkx as nx
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from dotenv import load_dotenv
from modules import data_access as db

load_dotenv(Path(__file__).with_name(".env"))
st.set_page_config(page_title="NOC Monitor", page_icon="🖧", layout="wide")
st.title("Network Operations Center")
st.caption("Monitoring and incident management prototype · PostgreSQL-backed")
PAGES = ["Dashboard","Devices","Interfaces and IPs","Links and VLANs","Metrics","Alerts","Incidents","Reports (SQL Explorer)","Design and Constraints demo"]
page = st.sidebar.radio("Navigate", PAGES)

def q(sql, params=()): return db.query(sql, params)
def err(exc): st.error(f"{getattr(exc,'pgcode',None) or type(exc).__name__}: {exc}")
def devices(): return q(db.APP_SQL['line_19'])

if page == "Dashboard":
    d=q(db.APP_SQL['device_status_counts']); a=q(db.APP_SQL['open_alert_severity_counts']); i=q(db.APP_SQL['open_incident_count']); r=q(db.APP_SQL['avg_resolution_minutes'])
    cols=st.columns(6)
    for col,status in zip(cols[:2],["UP","DOWN"]): col.metric(f"Devices {status}",int(d.loc[d.status==status,"n"].sum()) if not d.empty else 0)
    for col,sev in zip(cols[2:5],["CRITICAL","WARNING","INFO"]): col.metric(f"Open {sev.lower()} alerts",int(a.loc[a.severity==sev,"n"].sum()) if not a.empty else 0)
    cols[5].metric("Open incidents",int(i.iloc[0,0]) if not i.empty else 0); st.metric("Average resolution time (minutes)",round(float(r.iloc[0,0] or 0),1) if not r.empty else 0)
    l,rcol=st.columns(2)
    with l:
        trend=q(db.APP_SQL['line_29']); st.subheader("Alerts over time")
        if not trend.empty: st.plotly_chart(px.line(trend,x="hour",y="alerts",color="severity"),use_container_width=True)
    with rcol:
        top=q(db.APP_SQL['line_32']); st.subheader("Top devices by alerts")
        if not top.empty: st.plotly_chart(px.bar(top,x="device_name",y="alert_count"),use_container_width=True)
    st.subheader("Latest CPU per device"); st.dataframe(q(db.APP_SQL['line_34']),use_container_width=True,hide_index=True)

elif page == "Devices":
    st.subheader("Devices"); df=devices(); term=st.text_input("Search")
    status_filter=st.multiselect("Filter by status",["UP","DOWN","DEGRADED","MAINTENANCE"])
    if term and not df.empty: df=df[df.device_name.str.contains(term,case=False,na=False)]
    if status_filter and not df.empty: df=df[df.status.isin(status_filter)]
    st.dataframe(df,use_container_width=True,hide_index=True)
    with st.expander("Add device"):
        with st.form("add_device"):
            name=st.text_input("Name"); typ=st.text_input("Type"); ip=st.text_input("Management IP"); status=st.selectbox("Status",["UP","DOWN","DEGRADED","MAINTENANCE"])
            if st.form_submit_button("Add"):
                try: db.execute(db.APP_SQL['line_44'],(name,typ or None,ip or None,status)); st.success("Added."); st.rerun()
                except Exception as exc: err(exc)
    all_d=devices()
    if not all_d.empty:
        ids={f"{x.device_name} (#{x.device_id})":x.device_id for x in all_d.itertuples()}; label=st.selectbox("Device detail",list(ids)); did=ids[label]; row=all_d[all_d.device_id==did].iloc[0]
        with st.form("edit_device"):
            name=st.text_input("Edit name",row.device_name); typ=st.text_input("Edit type",row.device_type or ""); ip=st.text_input("Edit management IP",row.management_ip or ""); status=st.selectbox("Edit status",["UP","DOWN","DEGRADED","MAINTENANCE"],index=["UP","DOWN","DEGRADED","MAINTENANCE"].index(row.status or "UP"))
            if st.form_submit_button("Save"):
                try: db.execute(db.APP_SQL['line_52'],(name,typ or None,ip or None,status,did)); st.rerun()
                except Exception as exc: err(exc)
        if st.button("Delete device"):
            try: db.execute(db.APP_SQL['line_55'],(did,)); st.success("Deleted."); st.rerun()
            except Exception as exc: err(exc)
        for title,sql,params in [("Interfaces and IPs",db.APP_SQL['device_interfaces_ips'],(did,)),("Links",db.APP_SQL['device_links'],(did,did)),("Recent metrics",db.APP_SQL['device_recent_metrics'],(did,)),("Alerts",db.APP_SQL['device_alerts'],(did,))]:
            with st.expander(title): st.dataframe(q(sql,params),use_container_width=True,hide_index=True)

elif page == "Interfaces and IPs":
    st.subheader("Interfaces and IP addresses"); d=devices()
    if not d.empty:
        opts={f"{x.device_name} (#{x.device_id})":x.device_id for x in d.itertuples()}
        with st.form("new_interface"):
            dev=st.selectbox("Device",list(opts)); name=st.text_input("Interface name",placeholder="Gi0/1"); mac=st.text_input("MAC address"); status=st.selectbox("Status",["UP","DOWN"])
            if st.form_submit_button("Add interface"):
                try: db.execute(db.APP_SQL['line_67'],(opts[dev],name,mac or None,status)); st.success("Interface added.")
                except Exception as exc: err(exc)
        ints=q(db.APP_SQL['line_69'])
        if not ints.empty:
            io={f"{x.device_name}/{x.interface_name} (#{x.interface_id})":x.interface_id for x in ints.itertuples()}
            with st.form("new_ips"):
                iface=st.selectbox("Interface",list(io)); ips=st.text_area("IP addresses, one per line"); mask=st.text_input("Subnet mask","255.255.255.0")
                if st.form_submit_button("Add IP rows"):
                    try:
                        values=[x.strip() for x in ips.splitlines() if x.strip()]
                        if not values: raise ValueError("Enter at least one IP address.")
                        with db.connect() as conn,conn.cursor() as cur:
                            for value in values: cur.execute(db.APP_SQL['line_79'],(io[iface],value,mask or None))
                        st.success(f"Added {len(values)} separate IP row(s).")
                    except Exception as exc: err(exc)
    st.dataframe(q(db.APP_SQL['line_82']),use_container_width=True,hide_index=True)

elif page == "Links and VLANs":
    st.subheader("Links and VLANs"); d=devices(); vlans=q(db.APP_SQL['line_85'])
    if len(d)>=2:
        opts={x.device_name:x.device_id for x in d.itertuples()}
        with st.form("new_link"):
            src=st.selectbox("Source",list(opts)); dst=st.selectbox("Target",list(opts),index=1); bw=st.selectbox("Bandwidth Mbps",[100,1000,10000]); status=st.selectbox("Link status",["UP","DEGRADED","DOWN"])
            if st.form_submit_button("Create link"):
                try: db.execute(db.APP_SQL['line_91'],(opts[src],opts[dst],bw,status)); st.success("Link created.")
                except Exception as exc: err(exc)
    with st.expander("Add VLAN"):
        with st.form("new_vlan"):
            name=st.text_input("VLAN name"); number=st.number_input("VLAN number",1,4094,100)
            if st.form_submit_button("Add VLAN"):
                try: db.execute(db.APP_SQL['line_97'],(name,int(number))); st.success("VLAN added.")
                except Exception as exc: err(exc)
    links=q(db.APP_SQL['line_99'])
    if not links.empty and not vlans.empty:
        lo={f"Link #{x.link_id} ({x.source_device_id} to {x.target_device_id})":x.link_id for x in links.itertuples()}; vo={f"{x.vlan_name} ({x.vlan_number})":x.vlan_id for x in vlans.itertuples()}; c1,c2=st.columns(2)
        with c1:
            ll=st.selectbox("Link",list(lo)); vv=st.selectbox("VLAN",list(vo))
            if st.button("Assign VLAN"):
                try: db.execute(db.APP_SQL['line_105'],(lo[ll],vo[vv])); st.success("Assigned.")
                except Exception as exc: err(exc)
        with c2:
            pairs=q(db.APP_SQL['line_108'])
            if not pairs.empty:
                po={f"Link #{x.link_id} / {x.vlan_name}":(x.link_id,x.vlan_id) for x in pairs.itertuples()}; p=st.selectbox("Assignment",list(po))
                if st.button("Remove VLAN assignment"): db.execute(db.APP_SQL['line_111'],po[p]); st.success("Removed.")
    st.dataframe(q(db.APP_SQL['line_112']),use_container_width=True,hide_index=True)
    if not links.empty:
        names={x.device_id:x.device_name for x in d.itertuples()}; g=nx.Graph(); g.add_nodes_from(names.values())
        for x in links.itertuples(): g.add_edge(names[x.source_device_id],names[x.target_device_id],status=x.link_status,bw=x.bandwidth)
        pos=nx.spring_layout(g,seed=42); fig=go.Figure()
        for u,v,data in g.edges(data=True):
            color={"UP":"#22a06b","DEGRADED":"#e6a700","DOWN":"#d64545"}.get(data["status"],"#888"); fig.add_trace(go.Scatter(x=[pos[u][0],pos[v][0]],y=[pos[u][1],pos[v][1]],mode="lines",line=dict(color=color,width=2),text=f"{u} to {v}: {data['status']} / {data['bw']} Mbps",hoverinfo="text",showlegend=False))
        fig.add_trace(go.Scatter(x=[pos[n][0] for n in g.nodes],y=[pos[n][1] for n in g.nodes],mode="markers+text",text=list(g.nodes),textposition="top center",marker=dict(size=18),showlegend=False)); fig.update_layout(title="Topology · green UP / amber DEGRADED / red DOWN",showlegend=False); st.plotly_chart(fig,use_container_width=True)

elif page == "Metrics":
    st.subheader("Record a metric"); d=devices()
    if not d.empty:
        opts={x.device_name:x.device_id for x in d.itertuples()}
        with st.form("metric"):
            dev=st.selectbox("Device",list(opts)); typ=st.selectbox("Type",["cpu_percent","memory_percent","bandwidth_mbps","latency_ms","packet_loss_percent"]); value=st.number_input("Value",min_value=0.0,value=50.0)
            if st.form_submit_button("Record"):
                try: db.execute(db.APP_SQL['line_128'],(opts[dev],typ,value)); st.success("Reading inserted; the trigger may open an alert.")
                except Exception as exc: err(exc)
    m=q(db.APP_SQL['line_130'])
    if not m.empty:
        selected=st.multiselect("Metric types",sorted(m.metric_type.unique()),default=sorted(m.metric_type.unique())); st.plotly_chart(px.line(m[m.metric_type.isin(selected)],x="recorded_at",y="metric_value",color="device_name",facet_row="metric_type"),use_container_width=True); st.dataframe(m.tail(100),use_container_width=True,hide_index=True)

elif page == "Alerts":
    st.subheader("Alerts"); c1,c2,c3=st.columns(3); sev=c1.multiselect("Severity",["INFO","WARNING","CRITICAL"],default=["INFO","WARNING","CRITICAL"]); statuses=c2.multiselect("Status",["OPEN","ACKNOWLEDGED","RESOLVED"],default=["OPEN","ACKNOWLEDGED"]); d=devices(); device=c3.selectbox("Device",["All"]+d.device_name.tolist())
    alerts=db.alerts_for_filter(sev,statuses,device); st.dataframe(alerts,use_container_width=True,hide_index=True); free=alerts[alerts.incident_id.isna()] if not alerts.empty else alerts
    if not free.empty:
        selected=st.multiselect("Unassigned alert IDs",free.alert_id.tolist())
        with st.form("new_incident"):
            desc=st.text_input("Incident description"); priority=st.selectbox("Priority",["LOW","MEDIUM","HIGH","CRITICAL"],index=2)
            if st.form_submit_button("Create incident and attach"):
                try: st.success(f"Created incident #{db.create_incident_for_alerts(desc,priority,selected)}"); st.rerun()
                except Exception as exc: err(exc)
        active=q(db.APP_SQL['line_146'])
        if not active.empty:
            io={f"#{x.incident_id}: {x.description}":x.incident_id for x in active.itertuples()}; label=st.selectbox("Existing incident",list(io)); selected2=st.multiselect("Alerts to attach",free.alert_id.tolist(),key="existing")
            if st.button("Attach alerts"):
                try: db.create_incident_for_alerts("", "LOW", selected2,io[label]); st.success("Attached."); st.rerun()
                except Exception as exc: err(exc)
    aid=st.number_input("Alert ID to acknowledge",min_value=1,step=1)
    if st.button("Acknowledge"):
        try: db.execute(db.APP_SQL['line_154'],(int(aid),)); st.success("Acknowledged if currently open.")
        except Exception as exc: err(exc)

elif page == "Incidents":
    st.subheader("Incidents"); inc=q(db.APP_SQL['line_158']); st.dataframe(inc,use_container_width=True,hide_index=True)
    if not inc.empty:
        opts={f"#{x.incident_id}: {x.description}":x.incident_id for x in inc.itertuples()}; label=st.selectbox("Incident detail",list(opts)); iid=opts[label]
        st.dataframe(q(db.APP_SQL['incident_resolution'],(iid,)),use_container_width=True,hide_index=True); st.dataframe(q(db.APP_SQL['incident_alert_details'],(iid,)),use_container_width=True,hide_index=True)
        status=st.selectbox("New status",["OPEN","IN_PROGRESS","RESOLVED","CLOSED"])
        if st.button("Update incident"):
            try: db.execute(db.APP_SQL['line_164'],(status,iid)); st.success("Updated."); st.rerun()
            except Exception as exc: err(exc)

elif page == "Reports (SQL Explorer)":
    st.subheader("Named report queries")
    for idx,(title,explanation,sql,analyze) in enumerate(db.report_queries()):
        with st.expander(title,expanded=idx==0):
            st.write(explanation); st.code(sql,language="sql"); params=()
            if "incident_id=%s" in sql:
                ii=q(db.APP_SQL['line_173'])
                if ii.empty: st.info("Create an incident first."); continue
                params=(st.selectbox("Incident ID",ii.incident_id.tolist(),key=f"rid{idx}"),)
            try:
                st.dataframe(q(sql,params),use_container_width=True,hide_index=True)
                if analyze:
                    st.caption("EXPLAIN ANALYZE"); st.code(db.explain_analyze(sql,params),language="text")
            except Exception as exc: err(exc)

elif page == "Design and Constraints demo":
    st.subheader("Schema and ER relationships"); st.write("Tables: network_device · device_interface · ip_address · network_link · vlan · link_vlan · monitoring_metric · incident · alert")
    st.markdown("network_device 1:N device_interface 1:N ip_address · network_device 1:N network_link (source and target) · network_link M:N vlan via link_vlan · network_device 1:N monitoring_metric 1:N alert · incident 1:N alert (optional on alert).")
    st.info("1NF: each IP has its own row. 2NF: link/VLAN pairs use a composite-key junction. 3NF: facts stay with device, metric, alert and incident; resolution duration is derived.")
    demos=[("Interface for a missing device",db.APP_SQL['demo_missing_device_interface']),("Duplicate MAC",db.APP_SQL['demo_duplicate_mac']),("Duplicate VLAN number",db.APP_SQL['demo_duplicate_vlan']), ("Link with identical endpoints",db.APP_SQL['demo_same_link_endpoint']), ("Duplicate link-VLAN pair",db.APP_SQL['demo_duplicate_link_vlan']), ("Metric without device",db.APP_SQL['demo_metric_missing_device']), ("Invalid alert severity",db.APP_SQL['demo_invalid_severity']), ("Delete device with interfaces",db.APP_SQL['demo_delete_referenced_device'])]
    for idx,(label,sql) in enumerate(demos):
        with st.expander(label):
            st.code(sql,language="sql")
            if st.button("Try operation (rollback)",key=f"demo{idx}"):
                try:
                    with db.connect() as conn:
                        conn.autocommit=False
                        with conn.cursor() as cur: cur.execute(sql)
                        conn.rollback(); st.warning("Operation succeeded; rolled back.")
                except Exception as exc: err(exc)
