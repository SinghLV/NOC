"""Shared Streamlit helpers used by the screen modules."""
from datetime import date, datetime, time, timedelta, timezone
import zlib

import pandas as pd
import streamlit as st
from modules import charts, data_access as db

# Plain-English explanations for the PostgreSQL error codes our constraints raise.
FRIENDLY_ERRORS = {
    "23502": "a required value is missing (NOT NULL constraint).",
    "23505": "that value already exists and must be unique (UNIQUE / PRIMARY KEY constraint).",
    "23514": "a value is not allowed here (CHECK constraint).",
    "25006": "your role has read-only access, so the database refused this change.",
    "42501": "your role is not allowed to do this (insufficient privilege).",
}


def q(sql, params=()):
    """Run a read query through the data-access layer."""
    return db.query(sql, params)


def friendly_message(exc):
    """Translate a constraint error into a sentence a user can act on."""
    code = getattr(exc, "pgcode", None)
    if code == "23503":
        if "update or delete" in str(exc):
            return "Refused: other rows still depend on this one (FOREIGN KEY). Remove its interfaces, links or metrics first."
        return "Refused: the row it points to does not exist (FOREIGN KEY constraint)."
    if code in FRIENDLY_ERRORS:
        return f"Refused: {FRIENDLY_ERRORS[code]}"
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__


def err(exc):
    """Show a friendly message, then the exact PostgreSQL error and SQLSTATE for the viva."""
    st.error(friendly_message(exc))
    code = getattr(exc, "pgcode", None)
    if code:
        st.caption(f"PostgreSQL said ({type(exc).__name__}, SQLSTATE {code}):")
        st.code(str(exc).strip(), language="text")


def blank_if_null(value):
    """Text for a form field: NULL arrives from pandas as None or NaN and must not become the string 'nan'."""
    return "" if value is None or pd.isna(value) else str(value)


def devices():
    """Load device rows for dropdowns and tables."""
    return q(db.APP_SQL["devices_list"])


PERIOD_PRESETS = {
    "Last 24 hours": 1,
    "Last 7 days": 7,
    "Last 30 days": 30,
    "Last 90 days": 90,
    "Last 12 months": 365,
    "Custom range": None,
}


def trend_bucket(start_ts, end_ts):
    """Pick a readable date_trunc unit for the chosen time span."""
    days = (end_ts - start_ts).total_seconds() / 86400
    if days <= 2:
        return "hour"
    if days <= 45:
        return "day"
    if days <= 180:
        return "week"
    return "month"


def period_picker(key_prefix="period", default="Last 30 days"):
    """Shared time-period selector returning (label, start_ts, end_ts)."""
    labels = list(PERIOD_PRESETS)
    choice = st.segmented_control(
        "Time period",
        labels,
        default=default,
        key=f"{key_prefix}_preset",
    ) or default
    now = datetime.now(timezone.utc)
    days = PERIOD_PRESETS[choice]
    if days is not None:
        start_ts = now - timedelta(days=days)
        end_ts = now
        return choice, start_ts, end_ts
    today = now.date()
    c1, c2 = st.columns(2)
    start_date = c1.date_input("From date", value=today - timedelta(days=30), max_value=today, key=f"{key_prefix}_from")
    end_date = c2.date_input("To date", value=today, max_value=today, key=f"{key_prefix}_to")
    if start_date > end_date:
        st.warning("Start date is after end date; swapping them.")
        start_date, end_date = end_date, start_date
    start_ts = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
    end_ts = datetime.combine(end_date, time.max, tzinfo=timezone.utc)
    label = f"{start_date.isoformat()} to {end_date.isoformat()}"
    return label, start_ts, end_ts


def chart_switcher(df, key, preset=None):
    """Let the user draw any result as any chart type; preset supplies the starting choices."""
    data = charts.prepare(df)
    numeric = charts.numeric_columns(data)
    if data.empty or not numeric:
        st.info("Nothing to chart: the result needs at least one row and one number column.")
        return
    columns = list(data.columns)
    # The widget keys include the column names, so a result with different columns starts from fresh defaults
    # instead of keeping choices that no longer fit (e.g. after switching the query builder's table).
    key = f"{key}_{preset.name if preset else 'custom'}_{zlib.crc32('|'.join(map(str, columns)).encode())}"
    x_default = preset.x if preset and preset.x in columns else next((c for c in columns if c not in numeric), columns[0])
    y_default = preset.y if preset and preset.y in numeric else numeric[-1]
    chart_default = preset.chart if preset else ("Histogram" if x_default == y_default else "Bar")
    c1, c2, c3, c4, c5 = st.columns(5)
    chart = c1.selectbox("Chart type", charts.CHART_TYPES, key=f"{key}_chart",
                         index=charts.CHART_TYPES.index(chart_default))
    x = c2.selectbox("Category / x axis", columns, index=columns.index(x_default), key=f"{key}_x")
    y = c3.selectbox("Value", numeric, index=numeric.index(y_default), key=f"{key}_y")
    split_options = ["(none)"] + [c for c in columns if c != x]
    split_default = preset.color if preset and preset.color in split_options else "(none)"
    split = c4.selectbox("Split by", split_options, index=split_options.index(split_default), key=f"{key}_split")
    how = c5.selectbox("Combine values by", list(charts.AGGREGATIONS), key=f"{key}_how")
    try:
        fig = charts.make_chart(df, chart, x, y, None if split == "(none)" else split, charts.AGGREGATIONS[how])
        st.plotly_chart(fig, width="stretch", key=f"{key}_fig")
    except ValueError as exc:
        st.warning(str(exc))
