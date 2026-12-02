"""Visual building blocks for the NOC console look: styles, icons and small HTML components. No SQL here."""
from html import escape
from urllib.parse import quote

# ---------- Colours shared with the charts ----------
CYAN, VIOLET, GREEN, AMBER, RED, BLUE, SLATE = "#22d3ee", "#a78bfa", "#34d399", "#fbbf24", "#f87171", "#60a5fa", "#64748b"
SEVERITY_COLORS = {"CRITICAL": RED, "WARNING": AMBER, "INFO": BLUE}
STATE_COLORS = {"ok": GREEN, "warn": AMBER, "bad": RED, "info": CYAN, "idle": SLATE}

# ---------- Icons: 24x24 line drawings used as CSS masks, because st.html strips inline SVG ----------
_ICON_PATHS = {
    "logo": '<path d="M12 2.5 20.5 7.25v9.5L12 21.5 3.5 16.75v-9.5z"/><path d="M7 12h2.5l1.5-3 2 6 1.5-3H17"/>',
    "server": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/>'
              '<path d="M7 7.5h.01M7 16.5h.01"/>',
    "alert": '<path d="M12 3.5 2.5 20h19L12 3.5z"/><path d="M12 10v4M12 17h.01"/>',
    "incident": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1M9 10h6M9 14h6M9 18h3"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "link": '<path d="M9 15l6-6"/><path d="M11 6l1-1a4 4 0 0 1 6 6l-1 1M13 18l-1 1a4 4 0 0 1-6-6l1-1"/>',
    "shield": '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6l7-3z"/><path d="M9 12l2 2 4-4"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.5"/><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13"/>'
                '<path d="M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
}


def icon(name, size=18):
    """An icon drawn in the current text colour."""
    return f'<span class="nc-i nc-i-{name}" style="width:{size}px;height:{size}px"></span>'


def _icon_css():
    rules = []
    for name, paths in _ICON_PATHS.items():
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" '
               f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>')
        uri = "data:image/svg+xml," + quote(svg)
        rules.append(f'.nc-i-{name} {{ -webkit-mask-image: url("{uri}"); mask-image: url("{uri}"); }}')
    return "\n".join(rules)


CSS = """
<style>
:root { --bg: #0a101d; --panel: #0f1729; --panel2: #131c30; --line: #1e2a44; --line2: #2a3958; --text: #dbe4f3;
  --muted: #8a9bb8; --dim: #5f7090; --cyan: #22d3ee; --violet: #a78bfa; --green: #34d399; --amber: #fbbf24; --red: #f87171;
  --mono: 'JetBrains Mono', ui-monospace, monospace; }

/* Backdrop: a faint grid with two glows, like a control-room wall */
[data-testid="stApp"] {
  background:
    radial-gradient(900px 480px at 8% -8%, rgba(34, 211, 238, .10), transparent 60%),
    radial-gradient(800px 460px at 100% 0%, rgba(167, 139, 250, .10), transparent 60%),
    linear-gradient(rgba(148, 163, 184, .035) 1px, transparent 1px) 0 0 / 44px 44px,
    linear-gradient(90deg, rgba(148, 163, 184, .035) 1px, transparent 1px) 0 0 / 44px 44px,
    var(--bg);
}
[data-testid="stHeader"] { background: rgba(10, 16, 29, .82); backdrop-filter: blur(10px); border-bottom: 1px solid var(--line); }
[data-testid="stTopNav"] { gap: 4px; }
[data-testid="stTopNav"] [data-testid="stTopNavSection"], [data-testid="stTopNav"] [data-testid="stPageLink-NavLink"] {
  border-radius: 10px; }
[data-testid="stTopNav"] p { font-weight: 600; letter-spacing: .01em; }
[data-testid="stMainBlockContainer"] { padding-top: 4.6rem; padding-bottom: 4rem; max-width: 1500px; }
[data-testid="stMain"] h3 { font-weight: 600; letter-spacing: -0.01em; }

.nc-i { display: inline-block; flex: none; background: currentColor; -webkit-mask-size: contain; mask-size: contain;
  -webkit-mask-repeat: no-repeat; mask-repeat: no-repeat; }
.nc-mono { font-family: var(--mono); }

/* Status lights */
.nc-led { width: 8px; height: 8px; border-radius: 50%; flex: none; display: inline-block; background: var(--c, #34d399);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c, #34d399) 18%, transparent), 0 0 12px var(--c, #34d399); }
.nc-led.pulse { animation: nc-pulse 1.8s ease-in-out infinite; }
@keyframes nc-pulse { 50% { box-shadow: 0 0 0 6px color-mix(in srgb, var(--c) 6%, transparent), 0 0 4px var(--c); } }

/* Console bar */
.nc-bar { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; padding: 14px 18px; border: 1px solid var(--line);
  border-radius: 16px; background: linear-gradient(180deg, rgba(19, 28, 48, .85), rgba(15, 23, 41, .85)); }
.nc-brand { display: flex; align-items: center; gap: 12px; }
.nc-logo { width: 42px; height: 42px; border-radius: 12px; display: flex; align-items: center; justify-content: center; color: #04121a;
  background: linear-gradient(135deg, var(--cyan), var(--violet)); box-shadow: 0 0 24px rgba(34, 211, 238, .35); }
.nc-brand-name { font-weight: 700; font-size: 1.18rem; letter-spacing: .02em; color: #f1f5fb; }
.nc-brand-name span { background: linear-gradient(90deg, var(--cyan), var(--violet)); -webkit-background-clip: text; background-clip: text;
  color: transparent; }
.nc-brand-sub { font-family: var(--mono); font-size: .68rem; color: var(--dim); letter-spacing: .08em; margin-top: 2px; }
.nc-sep { width: 1px; align-self: stretch; background: var(--line); }
.nc-db { display: flex; align-items: center; gap: 10px; color: var(--muted); font-family: var(--mono); font-size: .82rem; }
.nc-db b { color: var(--text); font-weight: 600; }
.nc-chips { display: flex; gap: 8px; flex-wrap: wrap; margin-left: auto; }
.nc-chip { display: inline-flex; align-items: center; gap: 9px; border: 1px solid var(--line2); background: rgba(10, 16, 29, .6);
  border-radius: 10px; padding: 7px 12px; font-family: var(--mono); font-size: .78rem; color: var(--text); white-space: nowrap; }

/* Page header */
.nc-head { padding: 26px 2px 10px; }
.nc-path { font-family: var(--mono); font-size: .8rem; color: var(--dim); }
.nc-path b { color: var(--cyan); font-weight: 500; }
.nc-title { font-size: 2.35rem; font-weight: 700; letter-spacing: -0.03em; color: #f8fafc; margin: 6px 0 6px; line-height: 1.12; }
.nc-sub { font-size: 1.02rem; color: var(--muted); max-width: 820px; line-height: 1.55; }
.st-key-head_actions [data-testid="stPageLink-NavLink"] { border: 1px solid var(--line2); background: var(--panel2);
  border-radius: 11px; padding: 9px 16px; }
.st-key-head_actions [data-testid="stPageLink-NavLink"] p { font-weight: 600; }
.st-key-head_actions [data-testid="stElementContainer"]:last-child [data-testid="stPageLink-NavLink"] {
  background: linear-gradient(135deg, var(--cyan), var(--violet)); border-color: transparent; box-shadow: 0 0 22px rgba(34, 211, 238, .25); }
.st-key-head_actions [data-testid="stElementContainer"]:last-child [data-testid="stPageLink-NavLink"] * { color: #04121a; }

/* Panels */
.nc-panel { border: 1px solid var(--line); border-radius: 16px; padding: 20px 22px;
  background: linear-gradient(180deg, rgba(19, 28, 48, .92), rgba(15, 23, 41, .92)); box-shadow: 0 12px 32px rgba(0, 0, 0, .25); }
.nc-label { font-family: var(--mono); font-size: .72rem; letter-spacing: .12em; text-transform: uppercase; color: var(--dim); }
.nc-alertline { display: flex; align-items: center; gap: 14px; border: 1px solid var(--line); border-left: 3px solid var(--c);
  border-radius: 12px; padding: 12px 18px; background: color-mix(in srgb, var(--c) 7%, #0f1729); }
.nc-alertline-title { font-weight: 600; color: #f1f5fb; }
.nc-alertline-text { color: var(--muted); font-size: .93rem; }
.nc-alertline-meta { margin-left: auto; font-family: var(--mono); font-size: .76rem; color: var(--dim); white-space: nowrap; }

/* Health ring + telemetry tiles */
.nc-hero { display: grid; grid-template-columns: minmax(300px, 1fr) 2.2fr; gap: 16px; }
@media (max-width: 1100px) { .nc-hero { grid-template-columns: 1fr; } }
.nc-health { display: flex; gap: 26px; align-items: center; }
.nc-ring { width: 150px; height: 150px; border-radius: 50%; flex: none; display: flex; align-items: center; justify-content: center;
  box-shadow: 0 0 34px rgba(34, 211, 238, .16); }
.nc-ring-in { width: 116px; height: 116px; border-radius: 50%; background: #0f1729; display: flex; flex-direction: column;
  align-items: center; justify-content: center; border: 1px solid var(--line); }
.nc-ring-in b { font-family: var(--mono); font-size: 1.9rem; color: #f8fafc; line-height: 1; }
.nc-ring-in span { font-family: var(--mono); font-size: .68rem; color: var(--dim); margin-top: 6px; letter-spacing: .08em; }
.nc-legend { display: grid; gap: 9px; font-size: .92rem; color: var(--muted); }
.nc-legend div { display: flex; align-items: center; gap: 10px; }
.nc-legend b { margin-left: auto; padding-left: 18px; font-family: var(--mono); color: var(--text); }
.nc-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; }
.nc-tile { position: relative; overflow: hidden; }
.nc-tile::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 2px; background: var(--c); box-shadow: 0 0 14px var(--c); }
.nc-tile-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; color: var(--c); }
.nc-tile-value { font-family: var(--mono); font-size: 2.35rem; font-weight: 600; color: #f8fafc; margin: 14px 0 6px; line-height: 1; }
.nc-tile-value small { font-size: .95rem; color: var(--muted); font-weight: 400; margin-left: 6px; }
.nc-tile-cap { color: var(--muted); font-size: .86rem; line-height: 1.5; }

/* Incident pipeline */
.nc-flow { display: flex; align-items: center; gap: 0; }
.nc-node { display: flex; flex-direction: column; align-items: center; gap: 8px; min-width: 104px; }
.nc-node-dot { width: 46px; height: 46px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-family: var(--mono); font-weight: 600; font-size: 1.05rem; color: var(--dim); border: 1px solid var(--line2); background: #0d1526; }
.nc-node.on .nc-node-dot { color: #04121a; background: var(--c); border-color: transparent; box-shadow: 0 0 18px var(--c); }
.nc-node-label { font-family: var(--mono); font-size: .74rem; letter-spacing: .08em; color: var(--muted); }
.nc-flow-line { flex: 1; height: 2px; min-width: 24px; margin-bottom: 26px; background: linear-gradient(90deg, var(--line2), var(--line2)); }
.nc-flow-side { margin-left: 30px; padding-left: 26px; border-left: 1px solid var(--line); min-width: 230px; }
.nc-flow-side b { font-family: var(--mono); font-size: 1.6rem; color: #f8fafc; }
.nc-meter { height: 6px; border-radius: 999px; background: #1a2540; overflow: hidden; margin: 10px 0 8px; }
.nc-meter div { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--cyan), var(--violet)); }

/* Card headings and alert feed */
.nc-card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 2px; }
.nc-card-title { font-size: 1.12rem; font-weight: 600; color: #f1f5fb; }
.nc-card-sub { font-size: .88rem; color: var(--muted); margin-top: 3px; }
.nc-tag { font-family: var(--mono); font-size: .7rem; color: var(--cyan); border: 1px solid rgba(34, 211, 238, .35);
  background: rgba(34, 211, 238, .08); border-radius: 7px; padding: 4px 8px; white-space: nowrap; }
.nc-feed { display: grid; gap: 2px; margin-top: 10px; }
.nc-feed-row { display: grid; grid-template-columns: 14px 92px 1fr auto; align-items: center; gap: 12px; padding: 10px 6px;
  border-bottom: 1px dashed var(--line); font-size: .9rem; }
.nc-feed-row:last-child { border-bottom: 0; }
.nc-feed-time { font-family: var(--mono); font-size: .76rem; color: var(--dim); }
.nc-feed-what b { color: #f1f5fb; font-weight: 600; }
.nc-feed-what span { color: var(--muted); }
.nc-feed-state { font-family: var(--mono); font-size: .7rem; padding: 3px 7px; border-radius: 6px; border: 1px solid var(--line2); color: var(--muted); }

/* Streamlit widgets as console panels */
[data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stMain"] [data-testid="stForm"],
[data-testid="stMain"] [data-testid="stExpander"] details {
  background: linear-gradient(180deg, rgba(19, 28, 48, .92), rgba(15, 23, 41, .92)); border-radius: 16px; }
[data-testid="stMain"] [data-testid="stTabs"] button p { font-weight: 600; }
[data-testid="stMain"] [data-testid="stMetricValue"] { font-family: var(--mono); }
</style>
"""


def css():
    """The full stylesheet, including the icon masks."""
    return CSS.replace("</style>", _icon_css() + "\n</style>")


# ---------- Shell ----------
def led(state="ok", pulse=False):
    return f'<span class="nc-led{" pulse" if pulse else ""}" style="--c:{STATE_COLORS[state]}"></span>'


def chip(text, state="ok", pulse=False):
    return f'<span class="nc-chip">{led(state, pulse)}{escape(text)}</span>'


def console_bar(database, version, chips):
    return (f'<div class="nc-bar"><div class="nc-brand"><div class="nc-logo">{icon("logo", 24)}</div><div>'
            '<div class="nc-brand-name">NOC <span>Console</span></div>'
            '<div class="nc-brand-sub">monitoring · incident management</div></div></div><div class="nc-sep"></div>'
            f'<div class="nc-db">{icon("database", 16)}<span><b>{escape(database)}</b> @ PostgreSQL {escape(version)}</span></div>'
            f'<div class="nc-chips">{"".join(chips)}</div></div>')


def page_header(path, title, subtitle):
    crumbs = " / ".join(escape(p) for p in path[:-1])
    return (f'<div class="nc-head"><div class="nc-path">{crumbs} / <b>{escape(path[-1])}</b></div>'
            f'<div class="nc-title">{escape(title)}</div><div class="nc-sub">{escape(subtitle)}</div></div>')


def alert_line(state, title, text, meta=""):
    """A slim status line with a coloured edge; state is 'ok', 'warn', 'bad' or 'info'."""
    meta_html = f'<div class="nc-alertline-meta">{escape(meta)}</div>' if meta else ""
    return (f'<div class="nc-alertline" style="--c:{STATE_COLORS[state]}">{led(state, state == "bad")}<div>'
            f'<div class="nc-alertline-title">{escape(title)}</div><div class="nc-alertline-text">{escape(text)}</div></div>'
            f'{meta_html}</div>')


# ---------- Dashboard pieces ----------
def health_panel(percent_up, segments, legend):
    """A ring whose arcs are (share %, colour) segments, with a legend of (label, count, state)."""
    stops, start = [], 0.0
    for share, color in segments:
        stops.append(f"{color} {start:.2f}% {start + share:.2f}%")
        start += share
    ring = f"conic-gradient({', '.join(stops) or '#1a2540 0 100%'})"
    rows = "".join(f'<div>{led(state)}{escape(label)}<b>{count}</b></div>' for label, count, state in legend)
    return (f'<div class="nc-panel"><div class="nc-label">Network health</div><div class="nc-health" style="margin-top:16px">'
            f'<div class="nc-ring" style="background:{ring}"><div class="nc-ring-in"><b>{percent_up:.0f}%</b>'
            f'<span>DEVICES UP</span></div></div><div class="nc-legend">{rows}</div></div></div>')


def tile(label, icon_name, value, suffix, caption, color):
    suffix_html = f"<small>{escape(suffix)}</small>" if suffix else ""
    return (f'<div class="nc-panel nc-tile" style="--c:{color}"><div class="nc-tile-top"><span class="nc-label">{escape(label)}</span>'
            f'{icon(icon_name, 18)}</div><div class="nc-tile-value">{escape(str(value))}{suffix_html}</div>'
            f'<div class="nc-tile-cap">{escape(caption)}</div></div>')


def hero(health, tiles):
    return f'<div class="nc-hero">{health}<div class="nc-tiles">{"".join(tiles)}</div></div>'


def pipeline(steps, side_label, side_value, side_pct, side_caption):
    """Incident lifecycle as connected nodes; steps are (label, count, colour)."""
    nodes = '<div class="nc-flow-line"></div>'.join(
        f'<div class="nc-node {"on" if count else ""}" style="--c:{color}"><div class="nc-node-dot">{count}</div>'
        f'<div class="nc-node-label">{escape(label)}</div></div>' for label, count, color in steps)
    side = (f'<div class="nc-flow-side"><div class="nc-label">{escape(side_label)}</div><b>{escape(side_value)}</b>'
            f'<div class="nc-meter"><div style="width:{side_pct:.1f}%"></div></div>'
            f'<div class="nc-tile-cap">{escape(side_caption)}</div></div>')
    return (f'<div class="nc-panel"><div class="nc-label">Incident lifecycle</div>'
            f'<div style="display:flex;align-items:center;margin-top:16px"><div class="nc-flow" style="flex:1">{nodes}</div>{side}</div></div>')


def card_head(title, subtitle="", tag=""):
    tag_html = f'<span class="nc-tag">{escape(tag)}</span>' if tag else ""
    sub = f'<div class="nc-card-sub">{escape(subtitle)}</div>' if subtitle else ""
    return f'<div class="nc-card-head"><div><div class="nc-card-title">{escape(title)}</div>{sub}</div>{tag_html}</div>'


def alert_feed(rows):
    """Newest alerts as a console event stream; rows are (severity, time text, device, detail, status)."""
    state = {"CRITICAL": "bad", "WARNING": "warn"}
    items = "".join(
        f'<div class="nc-feed-row">{led(state.get(sev, "info"), sev == "CRITICAL" and status == "OPEN")}'
        f'<span class="nc-feed-time">{escape(when)}</span><span class="nc-feed-what"><b>{escape(device)}</b> '
        f'<span>{escape(detail)}</span></span><span class="nc-feed-state">{escape(status)}</span></div>'
        for sev, when, device, detail, status in rows)
    return f'<div class="nc-feed">{items}</div>'


def style_figure(fig, height=300):
    """Compact, transparent plotly layout that sits inside a console panel."""
    fig.update_layout(height=height, margin=dict(l=4, r=4, t=8, b=4), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", legend=dict(orientation="h", y=1.1, x=0, title=None),
                      font=dict(color="#8a9bb8"))
    fig.update_xaxes(title=None, gridcolor="#1a2540", zeroline=False)
    fig.update_yaxes(title=None, gridcolor="#1a2540", zeroline=False)
    return fig
