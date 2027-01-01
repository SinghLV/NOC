"""Rule-based NLP-to-SQL translator for Ask the NOC.

Turns a plain-English question into a safe, parameterized read-only SELECT query with no external API key:
1. Normalize text and extract entities (time window, top-N limit, severity, status, priority, resource,
   plus live device / model / vendor / site names from the database catalog).
2. Score candidate intents using weighted keyword patterns.
3. Emit parameterized PostgreSQL SQL validated by sql_guard before execution.
"""
from collections import namedtuple
import re

from modules import sql_guard

NLQResult = namedtuple("NLQResult", "intent confidence explanation entities sql params chart_hint")

EXAMPLE_QUESTIONS = [
    "Which devices had the most alerts in the last 12 months?",
    "Which models get the most critical alerts in the last 30 days?",
    "Which resource crossed its threshold most often this year?",
    "Which operator handled the most incidents in the last 12 months?",
    "Show SLA breaches right now",
    "Show alert trend per month in the last 12 months",
    "Show all open high or critical incidents",
    "Show down or degraded devices",
    "Show average CPU and memory by device in the last 30 days",
    "How many critical alerts were raised in the last 30 days?",
]

RESOURCE_SYNONYMS = {
    "cpu_percent": ("cpu", "processor", "cpu_percent", "cpu load", "cpu usage"),
    "memory_percent": ("memory", "ram", "mem", "memory_percent", "memory usage"),
    "latency_ms": ("latency", "ping", "delay", "rtt", "latency_ms", "response time"),
    "packet_loss_percent": ("packet loss", "packet_loss", "packet_loss_percent", "drops", "loss"),
    "bandwidth_mbps": ("bandwidth", "throughput", "traffic", "bandwidth_mbps", "mbps"),
}

SEVERITY_SYNONYMS = {
    "CRITICAL": ("critical", "crit", "severe", "p1"),
    "WARNING": ("warning", "warn", "warnings"),
    "INFO": ("info", "informational"),
}

ALERT_STATUS_SYNONYMS = {
    "OPEN": ("open", "active", "unacknowledged", "unresolved"),
    "ACKNOWLEDGED": ("acknowledged", "acked", "ack"),
    "RESOLVED": ("resolved", "closed"),
}

INCIDENT_STATUS_SYNONYMS = {
    "OPEN": ("open", "active"),
    "IN_PROGRESS": ("in progress", "in_progress", "ongoing", "working"),
    "RESOLVED": ("resolved", "fixed"),
    "CLOSED": ("closed",),
}

PRIORITY_SYNONYMS = {
    "CRITICAL": ("critical",),
    "HIGH": ("high",),
    "MEDIUM": ("medium",),
    "LOW": ("low",),
}

DEVICE_STATUS_SYNONYMS = {
    "UP": ("up", "healthy", "online"),
    "DOWN": ("down", "offline", "unreachable"),
    "DEGRADED": ("degraded", "slow", "impaired"),
    "MAINTENANCE": ("maintenance", "maint"),
}

# Intent keyword rules: (intent, weight_phrases)
INTENT_RULES = [
    ("sla_breaches", (
        ("sla breach", 5.0), ("sla breaches", 5.0), ("sla", 3.5),
        ("past response time", 4.0), ("past target", 4.0), ("overdue alert", 3.5),
    )),
    ("top_models", (
        ("which model", 4.5), ("top model", 4.5), ("models", 3.0), ("model", 2.5),
        ("vendor", 3.0), ("vendors", 3.0), ("hardware", 2.0), ("equipment", 2.0),
    )),
    ("top_operators", (
        ("which operator", 4.5), ("top operator", 4.5), ("operator", 3.0), ("operators", 3.0),
        ("workload", 3.0), ("who handled", 4.0), ("it person", 3.0), ("handled most", 3.5),
        ("assigned to", 2.5), ("engineer", 2.5),
    )),
    ("top_resources", (
        ("which resource", 4.5), ("resources", 3.0), ("resource", 2.8),
        ("cross threshold", 4.5), ("crossed its threshold", 4.5), ("crossing threshold", 4.5),
        ("crossed threshold", 4.5), ("threshold crossing", 4.5), ("threshold", 3.2),
        ("most breached", 3.5), ("metric type", 2.5),
    )),
    ("alert_trend", (
        ("trend", 4.0), ("over time", 4.0), ("per day", 4.0), ("by day", 4.0),
        ("per month", 4.0), ("by month", 4.0), ("per week", 4.0), ("by week", 4.0),
        ("per hour", 4.0), ("by hour", 4.0), ("daily", 3.0), ("monthly", 3.0), ("weekly", 3.0),
    )),
    ("top_devices", (
        ("which device", 3.8), ("top device", 4.2), ("noisiest", 4.5), ("noisy", 3.5),
        ("most alert", 4.5), ("most alerts", 4.5), ("highest alert", 4.0), ("worst device", 4.0),
        ("devices with most", 4.5), ("devices get most", 4.5), ("devices had most", 4.5),
    )),
    ("count_alerts", (
        ("how many alert", 4.5), ("how many critical", 4.2), ("how many warning", 4.2),
        ("count of alert", 4.2), ("total alert", 3.8), ("number of alert", 4.0),
        ("how many", 2.0),
    )),
    ("list_incidents", (
        ("incident", 3.5), ("incidents", 3.5), ("mttr", 4.0), ("resolution time", 4.0),
        ("who is handling", 3.8), ("outage", 3.0), ("ticket", 2.5),
    )),
    ("list_metrics", (
        ("reading", 3.2), ("readings", 3.2), ("average", 2.8), ("avg", 2.8), ("peak", 2.8),
        ("latest cpu", 4.0), ("cpu", 2.0), ("memory", 2.0), ("latency", 2.0),
        ("packet loss", 2.0), ("bandwidth", 2.2), ("utilization", 2.5), ("usage", 2.2),
    )),
    ("list_devices", (
        ("list device", 4.0), ("all device", 3.8), ("show device", 3.5), ("inventory", 3.8),
        ("devices", 2.2), ("device", 1.8), ("down", 2.0), ("degraded", 2.0), ("maintenance", 2.0),
        ("routers", 2.5), ("switches", 2.5), ("firewalls", 2.5),
    )),
    ("list_alerts", (
        ("alert", 2.8), ("alerts", 2.8), ("show alert", 3.5), ("list alert", 3.5),
    )),
]

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def _normalize(text):
    lowered = (text or "").strip().lower()
    cleaned = re.sub(r"[^\w\s.\-]", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def _has_phrase(text, phrase):
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def _extract_time_window(text):
    """Return (hours, label) or (None, 'all time')."""
    if "all time" in text or "ever" in text:
        return None, "all time"
    if _has_phrase(text, "today") or _has_phrase(text, "24 hours") or _has_phrase(text, "24h"):
        return 24, "last 24 hours"
    if _has_phrase(text, "yesterday"):
        return 48, "last 48 hours"
    if _has_phrase(text, "this week") or _has_phrase(text, "past week") or _has_phrase(text, "last week"):
        return 7 * 24, "last 7 days"
    if _has_phrase(text, "this month") or _has_phrase(text, "past month") or _has_phrase(text, "last month"):
        return 30 * 24, "last 30 days"
    if _has_phrase(text, "this year") or _has_phrase(text, "past year") or _has_phrase(text, "last year") or _has_phrase(text, "12 months"):
        return 365 * 24, "last 12 months"
    if _has_phrase(text, "quarter") or _has_phrase(text, "90 days") or _has_phrase(text, "3 months"):
        return 90 * 24, "last 90 days"

    match = re.search(r"(?:last|past|within|over the last|in the last)\s+(\d+)\s*(hour|hours|hr|hrs|day|days|week|weeks|month|months|year|years)", text)
    if match:
        n = int(match.group(1))
        unit = match.group(2)
        if unit.startswith("h"):
            return max(1, min(n, 24 * 3650)), f"last {n} hour{'s' if n != 1 else ''}"
        if unit.startswith("d"):
            return max(1, min(n, 3650)) * 24, f"last {n} day{'s' if n != 1 else ''}"
        if unit.startswith("w"):
            return max(1, min(n, 520)) * 7 * 24, f"last {n} week{'s' if n != 1 else ''}"
        if unit.startswith("m"):
            return max(1, min(n, 120)) * 30 * 24, f"last {n} month{'s' if n != 1 else ''}"
        if unit.startswith("y"):
            return max(1, min(n, 10)) * 365 * 24, f"last {n} year{'s' if n != 1 else ''}"
    return None, None


def _extract_limit(text, default):
    match = re.search(r"(?:top|first|best|worst|limit)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b", text)
    if match:
        raw = match.group(1)
        val = int(raw) if raw.isdigit() else NUMBER_WORDS[raw]
        return max(1, min(val, 200))
    return default


def _extract_multi(text, mapping):
    return [key for key, phrases in mapping.items() if any(_has_phrase(text, p) for p in phrases)]


def _extract_catalog_matches(text, values):
    if not values:
        return []
    found = []
    for val in values:
        if val and _has_phrase(text, val.lower()):
            found.append(val)
    return found


def _extract_bucket(text, hours):
    if "hour" in text or "hourly" in text:
        return "hour"
    if "day" in text or "daily" in text:
        return "day"
    if "week" in text or "weekly" in text:
        return "week"
    if "month" in text or "monthly" in text:
        return "month"
    if hours is None or hours > 180 * 24:
        return "month"
    if hours > 45 * 24:
        return "week"
    if hours > 48:
        return "day"
    return "hour"


def _score_intent(text, entities):
    scores = {}
    for intent, rules in INTENT_RULES:
        total = sum(weight for phrase, weight in rules if _has_phrase(text, phrase))
        if total > 0:
            scores[intent] = total

    # Disambiguation nudges
    if "top_models" in scores and "alert" in text:
        scores["top_models"] += 0.8
    if "top_devices" in scores and "model" not in text and "operator" not in text and "resource" not in text:
        scores["top_devices"] += 0.5
    if "top_resources" in scores and entities.get("resources"):
        scores["top_resources"] += 0.6
    if "list_incidents" in scores and "operator" not in text and "who handled" not in text:
        scores["list_incidents"] += 0.3
    if not scores:
        if entities.get("severities") or entities.get("alert_statuses"):
            scores["list_alerts"] = 2.0
        elif entities.get("devices") or entities.get("device_statuses"):
            scores["list_devices"] = 2.0
        elif entities.get("resources"):
            scores["list_metrics"] = 2.0
    if not scores:
        return "unmatched", 0.0
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    best_intent, best_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    confidence = min(0.98, max(0.35, (best_score / (best_score + max(1.5, runner_up * 0.6))) + 0.12))
    return best_intent, round(confidence, 2)


def _time_clause(column, hours, params):
    if hours is None:
        return None
    params.append(hours)
    return f"{column} >= now() - make_interval(hours => %s)"


def _build_query(intent, entities, text):
    params = []
    hours = entities["hours"]
    severities = entities["severities"]
    resources = entities["resources"]
    devices = entities["devices"]
    models = entities["models"]
    vendors = entities["vendors"]
    sites = entities["sites"]

    if intent == "sla_breaches":
        where = ["TRUE"]
        if severities:
            where.append("severity = ANY(%s)")
            params.append(severities)
        if devices:
            where.append("device_name = ANY(%s)")
            params.append(devices)
        sql = (
            "SELECT alert_id, severity, device_name, metric_type AS resource, metric_value, "
            "created_at, sla_minutes, minutes_open\n"
            "FROM v_sla_breaches\n"
            f"WHERE {' AND '.join(where)}\n"
            "ORDER BY (minutes_open - sla_minutes) DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Open alerts past their response-time SLA target.", ("bar", "device_name", "minutes_open")

    if intent == "top_devices":
        where = ["TRUE"]
        tc = _time_clause("a.created_at", hours, params)
        if tc:
            where.append(tc)
        if severities:
            where.append("a.severity = ANY(%s)")
            params.append(severities)
        if resources:
            where.append("m.metric_type = ANY(%s)")
            params.append(resources)
        if models:
            where.append("p.model = ANY(%s)")
            params.append(models)
        sql = (
            "SELECT d.device_name, COALESCE(p.vendor, 'Unknown') AS vendor, "
            "COALESCE(p.model, 'Unknown') AS model, COUNT(*) AS alerts, "
            "COUNT(*) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts, "
            "COUNT(*) FILTER (WHERE a.severity = 'WARNING') AS warning_alerts\n"
            "FROM alert a\n"
            "JOIN monitoring_metric m USING (metric_id)\n"
            "JOIN network_device d USING (device_id)\n"
            "LEFT JOIN device_profile p USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY d.device_id, d.device_name, p.vendor, p.model\n"
            "ORDER BY alerts DESC, critical_alerts DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Devices ranked by alert volume.", ("bar", "device_name", "alerts")

    if intent == "top_models":
        where = ["TRUE"]
        tc = _time_clause("a.created_at", hours, params)
        if tc:
            where.append(tc)
        if severities:
            where.append("a.severity = ANY(%s)")
            params.append(severities)
        if resources:
            where.append("m.metric_type = ANY(%s)")
            params.append(resources)
        sql = (
            "SELECT COALESCE(p.vendor, 'Unknown') AS vendor, "
            "COALESCE(p.model, 'Unknown') AS model, "
            "COUNT(DISTINCT d.device_id) AS devices, "
            "COUNT(*) AS alerts, "
            "ROUND(COUNT(*)::numeric / NULLIF(COUNT(DISTINCT d.device_id), 0), 1) AS alerts_per_device, "
            "COUNT(*) FILTER (WHERE a.severity = 'CRITICAL') AS critical_alerts\n"
            "FROM alert a\n"
            "JOIN monitoring_metric m USING (metric_id)\n"
            "JOIN network_device d USING (device_id)\n"
            "LEFT JOIN device_profile p USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY p.vendor, p.model\n"
            "ORDER BY alerts DESC, alerts_per_device DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Hardware models and vendors ranked by alert volume.", ("bar", "model", "alerts")

    if intent == "top_operators":
        where = ["TRUE"]
        tc = _time_clause("i.opened_at", hours, params)
        if tc:
            where.append(tc)
        sql = (
            "SELECT COALESCE(u.full_name, 'Unassigned') AS operator_name, "
            "COUNT(DISTINCT i.incident_id) AS incidents_handled, "
            "COUNT(DISTINCT i.incident_id) FILTER (WHERE i.resolved_at IS NOT NULL) AS incidents_resolved, "
            "COUNT(DISTINCT a.alert_id) AS alerts_handled, "
            "ROUND(AVG(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60) "
            "FILTER (WHERE i.resolved_at IS NOT NULL)::numeric, 1) AS avg_resolution_minutes\n"
            "FROM incident i\n"
            "LEFT JOIN incident_owner o ON o.incident_id = i.incident_id\n"
            "LEFT JOIN app_user u ON u.user_id = o.user_id\n"
            "LEFT JOIN alert a ON a.incident_id = i.incident_id\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY u.user_id, u.full_name\n"
            "ORDER BY incidents_handled DESC, alerts_handled DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "IT operators ranked by incidents and alerts handled.", ("bar", "operator_name", "incidents_handled")

    if intent == "top_resources":
        where = ["m.metric_type IN ('cpu_percent', 'memory_percent', 'latency_ms', 'packet_loss_percent')"]
        tc = _time_clause("m.recorded_at", hours, params)
        if tc:
            where.append(tc)
        if devices:
            where.append("d.device_name = ANY(%s)")
            params.append(devices)
        if resources:
            where.append("m.metric_type = ANY(%s)")
            params.append(resources)
        sql = (
            "SELECT m.metric_type AS resource, "
            "COUNT(*) AS readings, "
            "COUNT(a.alert_id) AS threshold_crossings, "
            "COUNT(a.alert_id) FILTER (WHERE a.severity = 'WARNING') AS warnings, "
            "COUNT(a.alert_id) FILTER (WHERE a.severity = 'CRITICAL') AS critical, "
            "ROUND(100.0 * COUNT(a.alert_id) / NULLIF(COUNT(*), 0), 2) AS crossing_rate_pct\n"
            "FROM monitoring_metric m\n"
            "JOIN network_device d USING (device_id)\n"
            "LEFT JOIN alert a ON a.metric_id = m.metric_id\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY m.metric_type\n"
            "ORDER BY threshold_crossings DESC, crossing_rate_pct DESC"
        )
        return sql, tuple(params), "Resources ranked by how often readings crossed alert thresholds.", ("bar", "resource", "threshold_crossings")

    if intent == "alert_trend":
        bucket = _extract_bucket(text, hours)
        params.append(bucket)
        where = ["TRUE"]
        tc = _time_clause("a.created_at", hours, params)
        if tc:
            where.append(tc)
        if severities:
            where.append("a.severity = ANY(%s)")
            params.append(severities)
        if devices:
            where.append("d.device_name = ANY(%s)")
            params.append(devices)
        sql = (
            "SELECT date_trunc(%s, a.created_at) AS period, a.severity, COUNT(*) AS alerts\n"
            "FROM alert a\n"
            "JOIN monitoring_metric m USING (metric_id)\n"
            "JOIN network_device d USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY 1, 2\n"
            "ORDER BY 1, 2"
        )
        return sql, tuple(params), f"Alert volume grouped by {bucket}.", ("line", "period", "alerts")

    if intent == "count_alerts":
        where = ["TRUE"]
        tc = _time_clause("a.created_at", hours, params)
        if tc:
            where.append(tc)
        if severities:
            where.append("a.severity = ANY(%s)")
            params.append(severities)
        if entities["alert_statuses"]:
            where.append("a.alert_status = ANY(%s)")
            params.append(entities["alert_statuses"])
        if devices:
            where.append("d.device_name = ANY(%s)")
            params.append(devices)
        sql = (
            "SELECT a.severity, a.alert_status, COUNT(*) AS alerts\n"
            "FROM alert a\n"
            "JOIN monitoring_metric m USING (metric_id)\n"
            "JOIN network_device d USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY a.severity, a.alert_status\n"
            "ORDER BY alerts DESC"
        )
        return sql, tuple(params), "Alert count broken down by severity and status.", ("bar", "severity", "alerts")

    if intent == "list_incidents":
        where = ["TRUE"]
        tc = _time_clause("i.opened_at", hours, params)
        if tc:
            where.append(tc)
        if entities["incident_statuses"]:
            where.append("i.incident_status = ANY(%s)")
            params.append(entities["incident_statuses"])
        if entities["priorities"]:
            where.append("i.priority = ANY(%s)")
            params.append(entities["priorities"])
        sql = (
            "SELECT i.incident_id, i.priority, i.incident_status, i.description, "
            "COALESCE(u.full_name, 'Unassigned') AS handled_by, i.opened_at, i.resolved_at, "
            "ROUND(EXTRACT(EPOCH FROM (i.resolved_at - i.opened_at)) / 60, 1) AS resolution_minutes, "
            "COUNT(a.alert_id) AS alert_count\n"
            "FROM incident i\n"
            "LEFT JOIN incident_owner o ON o.incident_id = i.incident_id\n"
            "LEFT JOIN app_user u ON u.user_id = o.user_id\n"
            "LEFT JOIN alert a ON a.incident_id = i.incident_id\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY i.incident_id, u.full_name\n"
            "ORDER BY i.opened_at DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Matching incidents with owner, alert count and resolution time.", ("bar", "priority", "alert_count")

    if intent == "list_metrics":
        where = ["TRUE"]
        tc = _time_clause("m.recorded_at", hours, params)
        if tc:
            where.append(tc)
        if devices:
            where.append("d.device_name = ANY(%s)")
            params.append(devices)
        if resources:
            where.append("m.metric_type = ANY(%s)")
            params.append(resources)
        sql = (
            "SELECT d.device_name, m.metric_type AS resource, "
            "COUNT(*) AS readings, "
            "ROUND(AVG(m.metric_value)::numeric, 2) AS avg_value, "
            "ROUND(MAX(m.metric_value)::numeric, 2) AS max_value, "
            "ROUND(MIN(m.metric_value)::numeric, 2) AS min_value\n"
            "FROM monitoring_metric m\n"
            "JOIN network_device d USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "GROUP BY d.device_name, m.metric_type\n"
            "ORDER BY max_value DESC\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Aggregated metric statistics per device and resource.", ("bar", "device_name", "avg_value")

    if intent == "list_devices":
        where = ["TRUE"]
        if entities["device_statuses"]:
            where.append("d.status = ANY(%s)")
            params.append(entities["device_statuses"])
        if devices:
            where.append("d.device_name = ANY(%s)")
            params.append(devices)
        if models:
            where.append("p.model = ANY(%s)")
            params.append(models)
        if vendors:
            where.append("p.vendor = ANY(%s)")
            params.append(vendors)
        if sites:
            where.append("p.site = ANY(%s)")
            params.append(sites)
        sql = (
            "SELECT d.device_name, d.device_type, COALESCE(p.vendor, 'Unknown') AS vendor, "
            "COALESCE(p.model, 'Unknown') AS model, COALESCE(p.site, 'Unknown') AS site, "
            "d.management_ip, d.status\n"
            "FROM network_device d\n"
            "LEFT JOIN device_profile p USING (device_id)\n"
            f"WHERE {' AND '.join(where)}\n"
            "ORDER BY d.device_name\n"
            f"LIMIT {int(entities['limit'])}"
        )
        return sql, tuple(params), "Network devices matching your criteria.", None

    # Default list_alerts
    where = ["TRUE"]
    tc = _time_clause("a.created_at", hours, params)
    if tc:
        where.append(tc)
    if severities:
        where.append("a.severity = ANY(%s)")
        params.append(severities)
    if entities["alert_statuses"]:
        where.append("a.alert_status = ANY(%s)")
        params.append(entities["alert_statuses"])
    if devices:
        where.append("d.device_name = ANY(%s)")
        params.append(devices)
    if models:
        where.append("p.model = ANY(%s)")
        params.append(models)
    if resources:
        where.append("m.metric_type = ANY(%s)")
        params.append(resources)
    sql = (
        "SELECT a.alert_id, a.created_at, a.severity, a.alert_status, d.device_name, "
        "COALESCE(p.model, 'Unknown') AS model, m.metric_type AS resource, m.metric_value, a.incident_id, a.message\n"
        "FROM alert a\n"
        "JOIN monitoring_metric m USING (metric_id)\n"
        "JOIN network_device d USING (device_id)\n"
        "LEFT JOIN device_profile p USING (device_id)\n"
        f"WHERE {' AND '.join(where)}\n"
        "ORDER BY a.created_at DESC\n"
        f"LIMIT {int(entities['limit'])}"
    )
    return sql, tuple(params), "Alerts matching your filters.", None


def translate(question, catalog=None):
    """Translate a plain-English question into an NLQResult (validated by sql_guard).

    catalog: optional dict with keys devices, models, vendors, sites from the live DB.
    """
    catalog = catalog or {}
    text = _normalize(question)
    if not text:
        return NLQResult("unmatched", 0.0, "Type a question in plain English first.", {}, None, (), None)

    hours, time_label = _extract_time_window(text)
    entities = {
        "hours": hours,
        "time_label": time_label or "all time",
        "severities": _extract_multi(text, SEVERITY_SYNONYMS),
        "alert_statuses": _extract_multi(text, ALERT_STATUS_SYNONYMS),
        "incident_statuses": _extract_multi(text, INCIDENT_STATUS_SYNONYMS),
        "priorities": _extract_multi(text, PRIORITY_SYNONYMS),
        "device_statuses": _extract_multi(text, DEVICE_STATUS_SYNONYMS),
        "resources": _extract_multi(text, RESOURCE_SYNONYMS),
        "devices": _extract_catalog_matches(text, catalog.get("devices")),
        "models": _extract_catalog_matches(text, catalog.get("models")),
        "vendors": _extract_catalog_matches(text, catalog.get("vendors")),
        "sites": _extract_catalog_matches(text, catalog.get("sites")),
    }
    intent, confidence = _score_intent(text, entities)
    if intent == "unmatched":
        return NLQResult(
            "unmatched", 0.0,
            "I couldn't map that question to a NOC query. Try asking about alerts, SLA breaches, "
            "devices, models, operators, resources, incidents, or metrics.",
            entities, None, (), None,
        )

    default_limit = 10 if intent.startswith("top_") else 100
    entities["limit"] = _extract_limit(text, default_limit)
    raw_sql, params, explanation, chart_hint = _build_query(intent, entities, text)
    safe_sql = sql_guard.readonly_statement(raw_sql)
    return NLQResult(intent, confidence, explanation, entities, safe_sql, params, chart_hint)
