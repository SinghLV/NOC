"""One function that draws any dataframe as any of the Analytics Studio chart types."""
import pandas as pd
import plotly.express as px

CHART_TYPES = [
    "Bar", "Horizontal bar", "Stacked bar", "Line", "Area", "Pie", "Donut",
    "Treemap", "Sunburst", "Heatmap", "Funnel", "Scatter", "Box", "Histogram",
]
AGGREGATIONS = {"Sum": "sum", "Average": "mean", "Count": "count", "Max": "max", "Min": "min"}
NEEDS_SECOND_DIMENSION = {"Stacked bar", "Heatmap"}
RAW_CHARTS = {"Scatter", "Box", "Histogram"}  # drawn from individual rows, not aggregated


def numeric_columns(df):
    return [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]


def prepare(df):
    """Make database values chart-friendly: Decimal -> float, timezone-aware -> the same wall-clock time without zone."""
    out = df.copy()
    for column in out.columns:
        if out[column].dtype == object and out[column].map(lambda v: hasattr(v, "as_tuple")).any():
            out[column] = pd.to_numeric(out[column], errors="coerce")
        elif isinstance(out[column].dtype, pd.DatetimeTZDtype):
            out[column] = out[column].dt.tz_localize(None)
    return out


def _aggregate(df, x, y, color, how):
    keys = [k for k in (x, color) if k]
    grouped = df.groupby(keys, dropna=False, sort=False)[y]
    return (grouped.size() if how == "count" else grouped.agg(how)).reset_index(name=y)


def make_chart(df, chart, x, y, color=None, how="sum", title=None):
    """Return a plotly figure; raises ValueError when the chart type does not fit the chosen columns."""
    if chart not in CHART_TYPES:
        raise ValueError(f"Unknown chart type {chart!r}.")
    if df.empty:
        raise ValueError("The query returned no rows to chart.")
    data = prepare(df)
    if y not in numeric_columns(data):
        raise ValueError(f"{y!r} is not numeric; pick a number column for the value.")
    if color == x:
        color = None
    if x == y and chart not in RAW_CHARTS:
        raise ValueError(f"{chart} needs a category column that differs from the value column {y!r}; "
                         "pick another category, or use Histogram, Box or Scatter.")
    if chart in NEEDS_SECOND_DIMENSION and not color:
        raise ValueError(f"{chart} needs a second dimension (the 'split by' column).")
    if chart not in RAW_CHARTS:
        data = _aggregate(data, x, y, color, how)
    labels = {y: f"{y} ({how})"} if chart not in RAW_CHARTS and how != "sum" else {}

    if chart in ("Bar", "Stacked bar"):
        fig = px.bar(data, x=x, y=y, color=color, barmode="stack" if chart == "Stacked bar" else "group", labels=labels)
    elif chart == "Horizontal bar":
        fig = px.bar(data.sort_values(y), x=y, y=x, color=color, orientation="h", labels=labels)
    elif chart in ("Line", "Area"):
        draw = px.line if chart == "Line" else px.area
        fig = draw(data.sort_values(x), x=x, y=y, color=color, labels=labels, markers=chart == "Line")
    elif chart in ("Pie", "Donut"):
        totals = data.groupby(x, sort=False)[y].sum().reset_index()
        fig = px.pie(totals, names=x, values=y, hole=0.45 if chart == "Donut" else 0)
    elif chart in ("Treemap", "Sunburst"):
        draw = px.treemap if chart == "Treemap" else px.sunburst
        fig = draw(data.fillna("(none)"), path=[x, color] if color else [x], values=y)
    elif chart == "Heatmap":
        grid = data.pivot_table(index=color, columns=x, values=y, aggfunc="sum")
        fig = px.imshow(grid, text_auto=True, aspect="auto", color_continuous_scale="YlOrRd", labels={"color": y})
    elif chart == "Funnel":
        totals = data.groupby(x, sort=False)[y].sum().reset_index().sort_values(y, ascending=False)
        fig = px.funnel(totals, x=y, y=x)
    elif chart == "Scatter":
        fig = px.scatter(data, x=x, y=y, color=color)
    elif chart == "Box":
        fig = px.box(data, x=x, y=y, color=color, points="outliers")
    else:  # Histogram of the value column
        fig = px.histogram(data, x=y, color=color, nbins=30)
    fig.update_layout(title=title, margin=dict(l=10, r=10, t=40 if title else 10, b=10))
    return fig
