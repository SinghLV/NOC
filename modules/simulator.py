"""Live telemetry simulator: streams realistic readings into monitoring_metric so the database behaves like a live NOC.

Real collection from devices (SNMP) is out of scope, so each tick picks a few reporting devices and inserts one
reading per metric type: the device's typical value plus noise, and now and then a spike over a threshold.
Everything after the INSERT is done by PostgreSQL: trg_metric_raises_alert raises the alert and
trg_alert_degrades_device marks the device DEGRADED on a critical one. No SQL here; it lives in data_access.
"""
import random
import time

import streamlit as st
from modules import data_access as db

TICK_SECONDS = 5
DEVICES_PER_TICK = 3
SPIKE_CHANCE = 0.012  # per alerting reading: about 12 per tick, so roughly two new alerts a minute

# (warning, critical) thresholds of trg_metric_raises_alert; bandwidth never alerts.
THRESHOLDS = {"cpu_percent": (80, 90), "memory_percent": (85, 95), "latency_ms": (100, 250), "packet_loss_percent": (2, 5)}
NOISE = {"cpu_percent": 4.0, "memory_percent": 2.5, "bandwidth_mbps": 25.0, "latency_ms": 3.0, "packet_loss_percent": 0.12}
LIMITS = {"cpu_percent": (1, 100), "memory_percent": (1, 100), "bandwidth_mbps": (0, 100000),
          "latency_ms": (0.5, 5000), "packet_loss_percent": (0, 100)}


def generate(baselines, rng, devices_per_tick=DEVICES_PER_TICK, spike_chance=SPIKE_CHANCE):
    """One tick of readings from (device_id, metric_type, typical value) baselines: [(device_id, metric_type, value)]."""
    devices = sorted({device for device, _, _ in baselines})
    chosen = set(rng.sample(devices, min(devices_per_tick, len(devices))))
    rows = []
    for device, metric, typical in baselines:
        if device not in chosen or metric not in NOISE:
            continue
        if metric in THRESHOLDS and rng.random() < spike_chance:
            warning, critical = THRESHOLDS[metric]
            value = rng.uniform(warning, critical * 1.15)  # a spike: a warning or a critical reading
        else:
            value = typical + rng.gauss(0, NOISE[metric])
        low, high = LIMITS[metric]
        rows.append((int(device), metric, round(min(high, max(low, value)), 2)))
    return rows


def tick():
    """Insert one tick of readings if live mode is on and the last tick is old enough; returns the alerts raised."""
    now = time.monotonic()
    if now - st.session_state.get("last_tick", 0.0) < TICK_SECONDS - 0.5:
        return []
    st.session_state["last_tick"] = now
    rng = st.session_state.setdefault("sim_rng", random.Random())
    baselines = db.query(db.APP_SQL["sim_baselines"]).itertuples(index=False)
    readings = generate(list(baselines), rng)
    return db.insert_readings(readings) if readings else []
