"""Screen module for AI Insights: z-score and Isolation Forest anomaly detection, evaluated against seed labels."""
import plotly.express as px
import psycopg2
import streamlit as st
from modules import anomaly, data_access as db
from modules.ui_common import q, err

CONTAMINATIONS = ["auto", 0.02, 0.03, 0.05, 0.1]


@st.cache_data(show_spinner=False)
def _contamination_sweep(readings, labelled_ids, labels):
    return anomaly.contamination_sweep(readings, labelled_ids, labels, CONTAMINATIONS)


def _flag_label(row):
    if row.threshold_flag:
        return "threshold alert"
    if row.z_flag or row.if_flag:
        return "ML only"
    return "normal"


def render():
    st.subheader("AI Insights: anomaly detection")
    st.caption("The trigger only knows fixed thresholds. These models learn what is normal for each device and flag "
               "readings that are unusual for it, then are scored against the labels the seed wrote to "
               "db/ground_truth.csv. Labels are never used for fitting.")
    if not anomaly.LABELS_FILE.exists():
        st.warning("db/ground_truth.csv is missing. Run python db/seed.py to create the data and its labels.")
        return
    readings, labels = db.ml_readings(), anomaly.load_labels()
    if readings.empty:
        st.info("No readings yet. Run python db/seed.py.")
        return

    c1, c2, c3 = st.columns(3)
    method = c1.radio("Z-score method", ["classic", "robust"], horizontal=True,
                      help="classic: mean and standard deviation; robust: median and MAD")
    threshold = c2.slider("Flag when |z| is at least", 1.5, 6.0, anomaly.DEFAULT_Z[method], 0.1, key=f"z_{method}")
    contamination = c3.selectbox("Isolation Forest contamination", CONTAMINATIONS,
                                 index=CONTAMINATIONS.index(anomaly.DEFAULT_CONTAMINATION),
                                 help="The share of readings the model is told to expect as anomalies.")
    scored = anomaly.run_detectors(readings, method, threshold, contamination)
    labelled, unlabelled = anomaly.attach_labels(scored, labels)
    if unlabelled:
        st.info(f"{unlabelled} readings were added after seeding and have no label, so they are left out of the scores.")

    positives = int(labelled["is_anomaly"].sum())
    subtle = int((labelled["kind"] == "subtle").sum())
    st.markdown(f"#### How well each detector finds the {positives} labelled anomalies in {len(labelled)} readings")
    st.caption(f"{positives - subtle} anomalies cross a trigger threshold; {subtle} are 'subtle': far above that "
               "device's normal level but still under the threshold.")
    st.dataframe(anomaly.comparison(labelled, method, threshold, contamination), use_container_width=True, hide_index=True)

    group_size = int(readings.groupby(anomaly.GROUP).size().median())
    st.markdown("#### Reading the numbers honestly")
    st.markdown(
        f"- The data is synthetic and the labels are ours: we injected the anomalies, so these scores are optimistic.\n"
        f"- Each device and metric has only {group_size} readings. With population standard deviation a single "
        f"reading can never reach |z| above √(n−1) = {anomaly.max_classic_z(group_size):.2f}, so the textbook cut-off "
        "of 3 would flag almost nothing; 2.5 is used instead. The sweep below shows the trade-off rather than a tuned pick.\n"
        "- Every device has at most one injected anomaly per metric. Two anomalies in one group would raise its "
        "standard deviation and hide each other (masking); the robust z-score is less affected by that.\n"
        f"- Isolation Forest needs to be told roughly how many anomalies to expect. The default 5% is close to the "
        f"true {positives / len(labelled):.1%}; the contamination table shows how much precision and recall move "
        "when that guess is wrong.\n"
        "- Scoring is offline: each reading is compared with its device's whole 48-hour window, including later readings."
    )

    left, right = st.columns(2)
    with left:
        st.markdown("**Z-score threshold sweep**")
        thresholds = [1.5, 2.0, 2.5, 2.8, 3.0] if method == "classic" else [2.5, 3.5, 5.0, 8.0, 12.0]
        st.dataframe(anomaly.z_sweep(labelled, thresholds), use_container_width=True, hide_index=True)
    with right:
        st.markdown("**Isolation Forest contamination sweep**")
        st.dataframe(_contamination_sweep(readings, frozenset(labelled["metric_id"]), labels),
                     use_container_width=True, hide_index=True)

    st.markdown("#### Anomalies the models found that the thresholds missed")
    missed = labelled[(labelled["z_flag"] | labelled["if_flag"]) & ~labelled["threshold_flag"]]
    st.dataframe(missed[["metric_id", "device_name", "metric_type", "metric_value", "z_score", "if_score",
                         "z_flag", "if_flag", "kind", "reason"]].round(3), use_container_width=True, hide_index=True)
    false_alarms = labelled[(labelled["z_flag"] | labelled["if_flag"]) & (labelled["is_anomaly"] == 0)]
    with st.expander(f"False alarms: flagged by a model but labelled normal ({len(false_alarms)})"):
        st.dataframe(false_alarms[["metric_id", "device_name", "metric_type", "metric_value", "z_score", "if_score",
                                   "z_flag", "if_flag"]].round(3), use_container_width=True, hide_index=True)

    st.markdown("#### Readings by detector")
    metric_type = st.selectbox("Metric", sorted(readings["metric_type"].unique()), key="ai_metric")
    view = scored[scored["metric_type"] == metric_type].copy()
    view["flagged by"] = view.apply(_flag_label, axis=1)
    view["recorded_at"] = view["recorded_at"].dt.tz_localize(None)
    fig = px.scatter(view, x="recorded_at", y="metric_value", color="flagged by", hover_data=["device_name", "z_score"],
                     color_discrete_map={"threshold alert": "#d64545", "ML only": "#e6a700", "normal": "#9aa5b5"})
    st.plotly_chart(fig, use_container_width=True)

    st.markdown("#### Save scores to the database")
    st.caption("Writes one row per reading and model to anomaly_score (upsert). The view v_anomalies_without_alert "
               "then lists flagged readings that never raised an alert (Query 11).")
    if st.button("Save z-score and Isolation Forest scores", type="primary"):
        try:
            n = db.save_model_scores(f"zscore_{method}", zip(scored.metric_id, scored.z_score, scored.z_flag))
            db.save_model_scores("isolation_forest", zip(scored.metric_id, scored.if_score, scored.if_flag))
            st.success(f"Saved {n} scores for each model.")
        except psycopg2.Error as exc:
            err(exc)
    st.dataframe(q(db.ADDON_SQL["ml_saved_summary"]), use_container_width=True, hide_index=True)
    query_11 = db.named_queries()["11"]
    with st.expander(f"Query 11: {query_11.title}", expanded=True):
        st.code(query_11.display_sql, language="sql")
        st.dataframe(q(query_11.sql), use_container_width=True, hide_index=True)
