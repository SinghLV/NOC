"""Anomaly detection on monitoring readings and an honest evaluation against the seed's labels.

Detectors (all unsupervised: the labels are used only to score them afterwards):
- Static thresholds: the alerts trg_metric_raises_alert already raised (the baseline).
- Z-score: how unusual a reading is for its own device and metric type.
- Isolation Forest: scikit-learn model over two features (device baseline and fleet-wide level).
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

LABELS_FILE = Path(__file__).resolve().parents[1] / "db" / "ground_truth.csv"
GROUP = ["device_id", "metric_type"]
DEFAULT_Z = {"classic": 2.5, "robust": 3.5}
DEFAULT_CONTAMINATION = 0.05
SEED = 42


def load_labels(path=LABELS_FILE):
    """Labels written by db/seed.py: one row per seeded reading with is_anomaly and kind."""
    return pd.read_csv(path, usecols=["metric_id", "is_anomaly", "kind", "reason"])


def max_classic_z(n):
    """Largest |z| any point can reach in a group of n values using population std: sqrt(n - 1) (Shiffler, 1988)."""
    return float(np.sqrt(n - 1))


def robust_z(values, keys):
    """Modified z-score 0.6745 * (x - median) / MAD within each group (Iglewicz and Hoaglin)."""
    median = values.groupby(keys).transform("median")
    mad = (values - median).abs().groupby(keys).transform("median")
    return (0.6745 * (values - median) / mad.replace(0, np.nan)).fillna(0.0)


def zscore(readings, method="classic"):
    """|z| of every reading within its device and metric type."""
    keys = [readings[k] for k in GROUP]
    values = readings["metric_value"]
    if method == "robust":
        return robust_z(values, keys).abs()
    grouped = values.groupby(keys)
    std = grouped.transform(lambda s: s.std(ddof=0)).replace(0, np.nan)
    return ((values - grouped.transform("mean")) / std).fillna(0.0).abs()


def isolation_features(readings):
    """Two features per reading: unusual for this device, and unusual for this metric across the fleet."""
    values = readings["metric_value"]
    device_level = robust_z(values, [readings[k] for k in GROUP])
    fleet_level = robust_z(values, [readings["metric_type"]])
    return np.column_stack([device_level.clip(-50, 50), fleet_level.clip(-50, 50)])


def isolation_forest(readings, contamination=DEFAULT_CONTAMINATION):
    """Fit an Isolation Forest; returns (score where higher is more anomalous, flag)."""
    features = isolation_features(readings)
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=SEED).fit(features)
    return -model.score_samples(features), model.predict(features) == -1


def run_detectors(readings, z_method="classic", z_threshold=None, contamination=DEFAULT_CONTAMINATION):
    """Add score and flag columns for every detector to a copy of the readings."""
    out = readings.copy()
    out["threshold_flag"] = out["has_alert"].astype(bool)
    out["z_score"] = zscore(out, z_method)
    out["z_flag"] = out["z_score"] >= (z_threshold if z_threshold is not None else DEFAULT_Z[z_method])
    out["if_score"], out["if_flag"] = isolation_forest(out, contamination)
    return out


def attach_labels(scored, labels):
    """Join labels by metric_id; readings added after seeding have no label and are left out of scoring."""
    merged = scored.merge(labels, on="metric_id", how="left")
    return merged[merged["is_anomaly"].notna()].astype({"is_anomaly": int}), int(merged["is_anomaly"].isna().sum())


def evaluate(flags, labelled):
    """Confusion matrix, precision, recall and F1 of one detector, plus recall on subtle anomalies."""
    truth = labelled["is_anomaly"].astype(bool)
    flags = flags.astype(bool)
    tp, fp = int((flags & truth).sum()), int((flags & ~truth).sum())
    fn, tn = int((~flags & truth).sum()), int((~flags & ~truth).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    subtle = labelled["kind"] == "subtle"
    return {
        "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "precision": round(precision, 3), "recall": round(recall, 3), "F1": round(f1, 3),
        "subtle caught": f"{int((flags & subtle).sum())}/{int(subtle.sum())}",
    }


def comparison(labelled, z_method, z_threshold, contamination):
    """One evaluation row per detector."""
    return pd.DataFrame([
        {"detector": "Static thresholds (trigger alerts)", **evaluate(labelled["threshold_flag"], labelled)},
        {"detector": f"Z-score ({z_method}, |z| >= {z_threshold})", **evaluate(labelled["z_flag"], labelled)},
        {"detector": f"Isolation Forest (contamination {contamination})", **evaluate(labelled["if_flag"], labelled)},
    ])


def z_sweep(labelled, thresholds):
    """Precision and recall of the z-score detector across thresholds (shows the trade-off, not a tuned pick)."""
    return pd.DataFrame([{"threshold": t, **evaluate(labelled["z_score"] >= t, labelled)} for t in thresholds])


def contamination_sweep(readings, labelled_ids, labels, values):
    """Precision and recall of Isolation Forest for several contamination settings."""
    rows = []
    for c in values:
        _, flags = isolation_forest(readings, c)
        scored = readings.assign(flag=flags).merge(labels, on="metric_id")
        scored = scored[scored["metric_id"].isin(labelled_ids)]
        rows.append({"contamination": str(c), **evaluate(scored["flag"], scored)})
    return pd.DataFrame(rows)
