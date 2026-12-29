"""Input checks for every form, run before anything reaches the database (which still enforces its own constraints).

Each function returns an error message, or None when the value is acceptable.
"""
import ipaddress
import re

DEVICE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,48}$")
INTERFACE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._-]{0,49}$")
MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
PLAIN_TEXT = re.compile(r"^[\w .,:;()/&+@#'-]+$")
METRIC_RANGES = {"cpu_percent": (0, 100), "memory_percent": (0, 100), "packet_loss_percent": (0, 100),
                 "latency_ms": (0, 10_000), "bandwidth_mbps": (0, 400_000)}


def device_name(value):
    if not DEVICE_NAME.match(value or ""):
        return "Device name: 2-49 lower-case letters, digits, dots, dashes or underscores, e.g. core-rtr-03."
    return None


def ip_address(value, required=False):
    if not value:
        return "IP address is required." if required else None
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return f"'{value}' is not a valid IPv4 or IPv6 address."
    return None


def subnet_mask(value):
    if not value:
        return None
    try:
        ipaddress.IPv4Network(f"0.0.0.0/{value}")
    except ValueError:
        return f"'{value}' is not a valid subnet mask, e.g. 255.255.255.0."
    return None


def mac_address(value):
    if value and not MAC.match(value.lower()):
        return "MAC address must look like 02:00:0a:01:00:0b (six pairs of hex digits)."
    return None


def interface_name(value):
    if not INTERFACE_NAME.match(value or ""):
        return "Interface name: up to 50 letters, digits and / . _ -, e.g. Gi0/1."
    return None


def text(value, label, minimum=1, maximum=100):
    value = (value or "").strip()
    if not minimum <= len(value) <= maximum:
        return f"{label}: {minimum}-{maximum} characters."
    if not PLAIN_TEXT.match(value):
        return f"{label}: use letters, digits and common punctuation only."
    return None


def vlan_number(value):
    if not 1 <= int(value) <= 4094:
        return "VLAN number must be between 1 and 4094."
    return None


def metric_value(metric_type, value):
    low, high = METRIC_RANGES.get(metric_type, (0, 1_000_000))
    if not low <= float(value) <= high:
        return f"{metric_type} must be between {low} and {high}."
    return None


def first_problem(*problems):
    """The first error among several checks, or None."""
    return next((p for p in problems if p), None)
