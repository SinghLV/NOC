"""Turn report sections (title, SQL, dataframe) into PDF, Excel, CSV or HTML bytes."""
import base64
import html
import io
import re
import zipfile
from collections import namedtuple
from xml.sax.saxutils import escape

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  (backend must be chosen first)
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4, landscape  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.platypus import (Image, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table,  # noqa: E402
                                TableStyle)

Section = namedtuple("Section", "title sql data")
FORMATS = {
    "PDF": ("pdf", "application/pdf"),
    "Excel": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "CSV": ("csv", "text/csv"),
    "HTML": ("html", "text/html"),
}
PDF_ROW_LIMIT = 60


def display_frame(df):
    """Values as people read them: times in the database session's zone, durations as h:mm:ss, decimals as floats."""
    out = df.copy()
    for column in out.columns:
        series = out[column]
        if isinstance(series.dtype, pd.DatetimeTZDtype):
            out[column] = series.dt.strftime("%Y-%m-%d %H:%M")  # keeps the zone PostgreSQL returned
        elif pd.api.types.is_timedelta64_dtype(series) or series.map(lambda v: hasattr(v, "total_seconds")).any():
            out[column] = series.map(lambda v: "" if pd.isna(v) else str(pd.Timedelta(v).to_pytimedelta()).split(".")[0])
        elif series.map(lambda v: hasattr(v, "as_tuple")).any():
            out[column] = pd.to_numeric(series, errors="coerce")
    return out.astype(object).where(out.notna(), "")


def chart_png(df, x, y, title):
    """A simple bar chart as PNG bytes for the PDF and HTML reports."""
    fig, ax = plt.subplots(figsize=(7, 3), dpi=120)
    ax.bar(df[x].astype(str), pd.to_numeric(df[y]), color="#3b6ea8")
    ax.set_title(title, fontsize=10)
    ax.tick_params(axis="x", labelrotation=35, labelsize=7)
    ax.tick_params(axis="y", labelsize=7)
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png")
    plt.close(fig)
    return buffer.getvalue()


def _file_stem(title):
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "report"


def to_csv(sections):
    """One section -> a CSV file; several -> a ZIP holding one CSV (and its SQL) per section."""
    if len(sections) == 1:
        return sections[0].data.to_csv(index=False).encode("utf-8"), "csv", "text/csv"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for number, section in enumerate(sections, 1):
            stem = f"{number:02d}_{_file_stem(section.title)}"
            archive.writestr(f"{stem}.csv", section.data.to_csv(index=False))
            if section.sql:
                archive.writestr(f"{stem}.sql", section.sql + "\n")
    return buffer.getvalue(), "zip", "application/zip"


def to_excel(title, sections, meta):
    """A Summary sheet (metadata and SQL) plus one sheet per section."""
    buffer = io.BytesIO()
    summary = pd.DataFrame(
        [{"item": key, "value": str(value)} for key, value in meta.items()]
        + [{"item": f"SQL: {s.title}", "value": s.sql or "(computed)"} for s in sections]
    )
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="Summary", index=False)
        used = {"Summary"}
        for number, section in enumerate(sections, 1):
            name = f"{number} {section.title}"[:31].replace("/", "-")
            while name in used:
                name = name[:29] + f"{number:02d}"
            used.add(name)
            display_frame(section.data).to_excel(writer, sheet_name=name, index=False)
        for sheet in writer.book.worksheets:
            for column in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in column)
                sheet.column_dimensions[column[0].column_letter].width = min(max(10, width + 2), 60)
    return buffer.getvalue()


def to_html(title, sections, charts, meta):
    """A self-contained HTML page with tables, embedded chart images and each section's SQL."""
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        f"<title>{html.escape(title)}</title><style>",
        "body{font-family:system-ui,sans-serif;margin:24px;color:#1d2433}h1{margin-bottom:4px}",
        "table{border-collapse:collapse;margin:8px 0 18px;font-size:13px}",
        "th,td{border:1px solid #ccd3de;padding:4px 8px;text-align:left}th{background:#eef2f8}",
        "pre{background:#f5f7fa;padding:8px;font-size:12px;white-space:pre-wrap}.meta{color:#5b6475}",
        "</style></head><body>",
        f"<h1>{html.escape(title)}</h1>",
        "<p class='meta'>" + " · ".join(f"{html.escape(k)}: {html.escape(str(v))}" for k, v in meta.items()) + "</p>",
    ]
    for chart_title, png in charts:
        encoded = base64.b64encode(png).decode()
        parts.append(f"<img alt='{html.escape(chart_title)}' src='data:image/png;base64,{encoded}' style='max-width:100%'>")
    for section in sections:
        parts.append(f"<h2>{html.escape(section.title)}</h2>")
        parts.append(display_frame(section.data).to_html(index=False, escape=True, border=0) if not section.data.empty
                     else "<p><em>No rows.</em></p>")
        if section.sql:
            parts.append(f"<details><summary>SQL</summary><pre>{html.escape(section.sql)}</pre></details>")
    parts.append("</body></html>")
    return "\n".join(parts).encode("utf-8")


def to_pdf(title, sections, charts, meta):
    """A landscape A4 PDF: title, metadata, charts, then each section's table and SQL."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=title)
    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=7, leading=8.5)
    code = ParagraphStyle("code", parent=styles["Code"], fontSize=6.5, leading=8)
    story = [Paragraph(escape(title), styles["Title"]),
             Paragraph(escape(" · ".join(f"{k}: {v}" for k, v in meta.items())), styles["Normal"]), Spacer(1, 6)]
    for chart_title, png in charts:
        story += [Image(io.BytesIO(png), width=170 * mm, height=73 * mm), Spacer(1, 4)]
    for section in sections:
        story.append(Paragraph(escape(section.title), styles["Heading2"]))
        data = display_frame(section.data)
        if data.empty:
            story.append(Paragraph("No rows.", styles["Italic"]))
        else:
            shown = data.head(PDF_ROW_LIMIT)
            rows = [[Paragraph(f"<b>{escape(str(c))}</b>", cell) for c in shown.columns]]
            rows += [[Paragraph(escape(str(v)), cell) for v in record] for record in shown.itertuples(index=False)]
            width = doc.width / len(shown.columns)
            table = Table(rows, colWidths=[width] * len(shown.columns), repeatRows=1)
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#ccd3de")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(table)
            if len(data) > PDF_ROW_LIMIT:
                story.append(Paragraph(f"Showing {PDF_ROW_LIMIT} of {len(data)} rows; use Excel or CSV for all rows.", cell))
        if section.sql:
            story += [Spacer(1, 3), Preformatted(section.sql, code, maxLineLength=150)]
        story.append(Spacer(1, 8))
    doc.build(story)
    return buffer.getvalue()


def build(fmt, title, sections, charts, meta):
    """Return (bytes, file name, MIME type) for the chosen format."""
    stem = _file_stem(title)
    if fmt == "CSV":
        payload, extension, mime = to_csv(sections)
        return payload, f"{stem}.{extension}", mime
    extension, mime = FORMATS[fmt]
    if fmt == "PDF":
        payload = to_pdf(title, sections, charts, meta)
    elif fmt == "Excel":
        payload = to_excel(title, sections, meta)
    else:
        payload = to_html(title, sections, charts, meta)
    return payload, f"{stem}.{extension}", mime
