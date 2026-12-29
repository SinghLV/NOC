"""AI Insights detectors and the hash-chained audit ledger."""
import psycopg2
import pytest
from modules import anomaly, data_access as db, ledger


@pytest.fixture
def readings(cursor):
    cursor.execute(db.ADDON_SQL["ml_readings"])
    return db.frame(cursor)


def test_labels_cover_every_seeded_reading(readings):
    labels = anomaly.load_labels()
    assert set(labels["metric_id"]) == set(readings["metric_id"])
    assert labels["is_anomaly"].sum() == 25 and set(labels["kind"]) == {"normal", "threshold", "subtle"}


def test_models_find_subtle_anomalies_that_thresholds_miss(readings):
    labelled, unlabelled = anomaly.attach_labels(anomaly.run_detectors(readings), anomaly.load_labels())
    assert unlabelled == 0
    thresholds = anomaly.evaluate(labelled["threshold_flag"], labelled)
    zscore = anomaly.evaluate(labelled["z_flag"], labelled)
    forest = anomaly.evaluate(labelled["if_flag"], labelled)
    assert thresholds["precision"] == 1.0 and thresholds["subtle caught"] == "0/8"
    assert zscore["subtle caught"] == "8/8" and forest["subtle caught"] == "8/8"


def test_isolation_forest_is_deterministic(readings):
    first, second = anomaly.isolation_forest(readings), anomaly.isolation_forest(readings)
    assert (first[0] == second[0]).all() and (first[1] == second[1]).all()


def test_classic_z_cannot_exceed_its_bound(readings):
    assert anomaly.zscore(readings).max() <= anomaly.max_classic_z(10) + 1e-9


def test_saved_scores_feed_query_11(cursor, readings):
    scored = anomaly.run_detectors(readings)
    db.save_scores(cursor, "zscore_classic", zip(scored.metric_id, scored.z_score, scored.z_flag))
    cursor.execute(db.named_queries()["11"].sql)
    missed = db.frame(cursor)
    assert not missed.empty and missed["metric_type"].isin(["cpu_percent", "memory_percent", "latency_ms",
                                                           "packet_loss_percent", "bandwidth_mbps"]).all()


def test_python_hash_check_agrees_with_postgresql(cursor):
    cursor.execute(db.ADDON_SQL["ledger_rows"])
    rows = db.frame(cursor)
    cursor.execute(db.ADDON_SQL["ledger_verify"])
    assert ledger.verify(rows) == cursor.fetchone() and len(rows) > 0


def test_query_12_returns_one_incidents_trail(cursor):
    cursor.execute(db.named_queries()["12"].sql, (1,))
    rows = cursor.fetchall()
    assert rows and {(r[1], r[2]) for r in rows} == {("INCIDENT", 1)}


@pytest.mark.parametrize("statement", ["ledger_try_update", "ledger_try_delete", "ledger_try_truncate"])
def test_ledger_is_append_only(cursor, statement):
    with pytest.raises(psycopg2.errors.RaiseException, match="append-only"):
        cursor.execute(db.ADDON_SQL[statement])


def test_status_change_appends_a_valid_block(cursor):
    cursor.execute("SELECT COUNT(*) FROM audit_log")
    before = cursor.fetchone()[0]
    cursor.execute("SELECT MIN(incident_id) FROM incident WHERE incident_status <> 'CLOSED'")
    incident_id = cursor.fetchone()[0]
    cursor.execute("UPDATE incident SET incident_status = 'CLOSED' WHERE incident_id = %s", (incident_id,))
    cursor.execute("SELECT entity_type, action, new_value FROM audit_log ORDER BY audit_id DESC LIMIT 1")
    assert cursor.fetchone() == ("INCIDENT", "STATUS_CHANGED", "CLOSED")
    cursor.execute(db.ADDON_SQL["ledger_verify"])
    assert cursor.fetchone() == (True, None, before + 1)


@pytest.mark.parametrize("mode,breaks_at", [("edit", 5), ("delete", 6), ("forge", None)])
def test_tamper_demo_detects_and_rolls_back(app_db, mode, breaks_at):
    result = db.ledger_tamper(5, mode)
    valid, first_broken, _ = result["verify_during"]
    assert first_broken == breaks_at and valid == (breaks_at is None)
    if mode == "forge":
        assert result["head_before"] != result["head_during"]  # only the anchor reveals a full rehash
    assert bool(result["verify_after"][0])
