"""Tests for the Ask the NOC NLP-to-SQL engine (modules/nlq.py)."""
import pytest

from modules import nlq, sql_guard

CATALOG = {
    "devices": ["core-rtr-01", "fw-edge-01", "dist-sw-03"],
    "models": ["ASR 1001-X", "FortiGate 200F", "7050X3"],
    "vendors": ["Cisco", "Fortinet", "Arista"],
    "sites": ["Bengaluru DC", "Mumbai DC"],
}


@pytest.mark.parametrize("question,expected_intent", [
    ("Which devices had the most alerts in the last 12 months?", "top_devices"),
    ("Which models get the most critical alerts in the last 30 days?", "top_models"),
    ("Which resource crossed its threshold most often this year?", "top_resources"),
    ("Which operator handled the most incidents in the last 12 months?", "top_operators"),
    ("Show SLA breaches right now", "sla_breaches"),
    ("Show alert trend per month in the last 12 months", "alert_trend"),
    ("Show all open high or critical incidents", "list_incidents"),
    ("Show down or degraded devices", "list_devices"),
    ("Show average CPU and memory by device in the last 30 days", "list_metrics"),
    ("How many critical alerts were raised in the last 30 days?", "count_alerts"),
])
def test_intent_detection(question, expected_intent):
    result = nlq.translate(question, catalog=CATALOG)
    assert result.intent == expected_intent
    assert result.confidence > 0.3
    assert result.sql is not None
    # Every generated SQL must pass the read-only guard.
    assert sql_guard.readonly_statement(result.sql) == result.sql


def test_entity_extraction_time_limit_and_catalog():
    result = nlq.translate(
        "Top 5 critical cpu alerts on core-rtr-01 in the last 14 days",
        catalog=CATALOG,
    )
    assert result.entities["limit"] == 5
    assert result.entities["hours"] == 14 * 24
    assert result.entities["severities"] == ["CRITICAL"]
    assert result.entities["resources"] == ["cpu_percent"]
    assert result.entities["devices"] == ["core-rtr-01"]


def test_unmatched_question_returns_helpful_message():
    result = nlq.translate("What is the weather tomorrow?", catalog=CATALOG)
    assert result.intent == "unmatched"
    assert result.sql is None
    assert result.confidence == 0.0
