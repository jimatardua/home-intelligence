"""Renders the Utilities page: electricity, water & sewer, and gas.

Two outputs, written by generate_dashboard.py, same pattern as
cigar_dashboard: `index.html` (the page, with the first data snapshot
embedded so first paint isn't blank) and `data.json` (refetched every 60 s).

Every visible string is built in summary.py and carried in data.json; the
page's script only lays the cards out and draws the bars, so there is one
renderer for first paint and refreshes alike.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from site_shared import favicon, nav, theme

from utilities_dashboard.summary import Line, UtilitySummary

# One fixed color per utility, used for its card accent and its bars.
UTILITY_COLORS: dict[str, str] = {
    "electricity": "#f59e0b",
    "water": "#4da3ff",
    "gas": "#f97366",
}


@dataclass(frozen=True)
class DashboardContext:
    generated_at: datetime
    utilities: list[UtilitySummary]


def _line_dict(line: Line) -> dict:
    return {"label": line.label, "value": line.value, "note": line.note}


def _utility_dict(u: UtilitySummary) -> dict:
    return {
        "key": u.key,
        "label": u.label,
        "unit": u.unit,
        "color": UTILITY_COLORS.get(u.key, "#8b93a7"),
        "level": u.level,
        "as_of": u.as_of_text,
        "problem": u.problem,
        "headline": _line_dict(u.headline),
        "lines": [_line_dict(line) for line in u.lines],
        "month": [_line_dict(line) for line in u.month],
        "notes": list(u.notes),
        "bars": [
            {"day": b.day.isoformat(), "v": None if b.amount is None else round(b.amount, 3), "partial": b.partial}
            for b in u.bars
        ],
    }


def _data_dict(ctx: DashboardContext) -> dict:
    return {
        "generated_at": ctx.generated_at.isoformat(),
        "utilities": [_utility_dict(u) for u in ctx.utilities],
    }


def render_data_json(ctx: DashboardContext) -> str:
    return json.dumps(_data_dict(ctx))


def render_html(ctx: DashboardContext) -> str:
    # `</` can't appear inside the inline script; json.dumps never emits it
    # unescaped for our data, but guard anyway since notes are free text.
    initial_data = json.dumps(_data_dict(ctx)).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Utilities</title>
{favicon.render_favicon_links()}
{theme.render_theme_bootstrap_script()}
<style>
{theme.render_theme_style_block()}
:root{{--r:16px;--gap:16px}}
{nav.NAV_STYLE}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--text);padding:3vh 3vw;display:flex;flex-direction:column;gap:var(--gap)}}
h1{{font-size:min(4vw,28px);font-weight:800}}
h2{{font-size:14px;color:var(--muted);text-transform:uppercase;letter-spacing:.6px;font-weight:700}}
.generated-at{{font-size:13px;color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:var(--gap)}}
.card{{background:var(--card);border-radius:var(--r);padding:18px 20px;display:flex;flex-direction:column;gap:10px}}
.card-head{{display:flex;justify-content:space-between;align-items:baseline;gap:8px}}
.card-title{{font-size:14px;color:var(--muted);text-transform:uppercase;letter-spacing:.6px;font-weight:700}}
.as-of{{font-size:12px;color:var(--muted);display:flex;align-items:center;gap:6px;white-space:nowrap}}
.dot{{width:8px;height:8px;border-radius:50%;display:inline-block;background:var(--muted)}}
.dot.ok{{background:#34d399}}
.dot.aging{{background:var(--caution)}}
.dot.stale,.dot.no-data{{background:var(--warn)}}
.problem{{color:var(--warn);font-weight:700;font-size:13px}}
.headline-label{{font-size:12px;color:var(--muted)}}
.headline-value{{font-size:min(6vw,36px);font-weight:800;line-height:1.1}}
.note{{font-size:12px;color:var(--muted)}}
.rows{{display:flex;flex-direction:column;gap:4px;border-top:1px solid var(--bg);padding-top:8px}}
.row{{display:flex;justify-content:space-between;gap:10px;font-size:14px}}
.row .label{{color:var(--muted)}}
.row .label{{flex:0 1 auto}}
.row .value{{font-weight:700;text-align:right;display:flex;flex-direction:column;align-items:flex-end}}
.row .value .note{{font-weight:400}}
.notes{{font-size:11.5px;color:var(--muted);line-height:1.4;margin-top:auto}}
.trend{{background:var(--card);border-radius:var(--r);padding:16px 20px;display:flex;flex-direction:column;gap:14px}}
.trend-row .trend-label{{font-size:13px;color:var(--muted);margin-bottom:4px;display:flex;justify-content:space-between}}
.trend-row svg{{width:100%;height:70px;display:block}}
@media(max-width:900px){{.cards{{grid-template-columns:1fr}}}}
</style>
</head>
<body>

{nav.render_nav_html("utilities")}
{nav.render_swipe_nav_script("utilities")}

<div>
  <h1>Utilities</h1>
  <div class="generated-at" id="generated-at"></div>
</div>

<div class="cards" id="cards"></div>

<div class="trend">
  <h2>Daily use, last 30 days</h2>
  <div id="trends"></div>
</div>

<script>
const REFRESH_MS = 60000;

function esc(s) {{
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);
}}

function rowHtml(line) {{
  const note = line.note ? `<span class="note">${{esc(line.note)}}</span>` : '';
  return `<div class="row"><span class="label">${{esc(line.label)}}</span><span class="value">${{esc(line.value)}}${{note}}</span></div>`;
}}

function cardHtml(u) {{
  const problem = u.problem ? `<div class="problem">${{esc(u.problem)}}</div>` : '';
  const headNote = u.headline.note ? `<div class="note">${{esc(u.headline.note)}}</div>` : '';
  const lines = (u.lines || []).length ? `<div class="rows">${{u.lines.map(rowHtml).join('')}}</div>` : '';
  const month = (u.month || []).length ? `<div class="rows">${{u.month.map(rowHtml).join('')}}</div>` : '';
  const notes = (u.notes || []).map(n => `<div>${{esc(n)}}</div>`).join('');
  return `<div class="card" style="border-top:3px solid ${{u.color}}">
    <div class="card-head"><span class="card-title">${{esc(u.label)}}</span>
      <span class="as-of"><span class="dot ${{esc(u.level)}}"></span>${{esc(u.as_of)}}</span></div>
    ${{problem}}
    <div><div class="headline-label">${{esc(u.headline.label)}}</div>
      <div class="headline-value">${{esc(u.headline.value)}}</div>${{headNote}}</div>
    ${{lines}}${{month}}
    <div class="notes">${{notes}}</div>
  </div>`;
}}

function drawBars(svgEl, bars, color, unit) {{
  const width = svgEl.clientWidth || 600, height = 70;
  svgEl.setAttribute('viewBox', `0 0 ${{width}} ${{height}}`);
  const values = bars.filter(b => b.v != null).map(b => b.v);
  if (!bars.length || !values.length) {{
    svgEl.innerHTML = '';
    return;
  }}
  const mutedColor = getComputedStyle(document.documentElement).getPropertyValue('--muted').trim() || '#8b93a7';
  const padBottom = 14, padTop = 4;
  const maxV = Math.max(...values) || 1;
  const slot = width / bars.length;
  const barW = Math.max(2, slot * 0.72);
  let html = '';
  bars.forEach((b, i) => {{
    const x = i * slot + (slot - barW) / 2;
    if (b.v == null) {{
      // A gap, not a zero: a short tick on the baseline.
      html += `<rect x="${{x.toFixed(1)}}" y="${{height - padBottom - 1}}" width="${{barW.toFixed(1)}}" height="1" fill="${{mutedColor}}" opacity="0.5"/>`;
      return;
    }}
    const h = Math.max(1, (height - padBottom - padTop) * (b.v / maxV));
    const y = height - padBottom - h;
    const opacity = b.partial ? 0.4 : 1;
    const day = new Date(b.day + 'T12:00:00');
    const label = day.toLocaleDateString([], {{month: 'short', day: 'numeric'}});
    html += `<rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{h.toFixed(1)}}" rx="1.5" fill="${{color}}" opacity="${{opacity}}"><title>${{esc(label)}}: ${{b.v.toFixed(2)}} ${{esc(unit)}}${{b.partial ? ' (partial day)' : ''}}</title></rect>`;
  }});
  const fmt = d => new Date(d + 'T12:00:00').toLocaleDateString([], {{month: 'short', day: 'numeric'}});
  html += `<text x="0" y="${{height - 2}}" font-size="11" fill="${{mutedColor}}">${{fmt(bars[0].day)}}</text>`;
  html += `<text x="${{width}}" y="${{height - 2}}" text-anchor="end" font-size="11" fill="${{mutedColor}}">${{fmt(bars[bars.length - 1].day)}}</text>`;
  svgEl.innerHTML = html;
}}

let lastData = null;

function applyData(d) {{
  lastData = d;
  document.getElementById('generated-at').textContent =
    'Updated ' + new Date(d.generated_at).toLocaleTimeString([], {{hour: 'numeric', minute: '2-digit'}});
  const utilities = d.utilities || [];
  document.getElementById('cards').innerHTML = utilities.map(cardHtml).join('');
  document.getElementById('trends').innerHTML = utilities.map(u => {{
    const values = (u.bars || []).filter(b => b.v != null).map(b => b.v);
    const peak = values.length ? Math.max(...values).toFixed(u.unit === 'kWh' ? 1 : 2) + ' ' + u.unit + ' peak' : 'no data';
    return `<div class="trend-row"><div class="trend-label"><span>${{esc(u.label)}}</span><span>${{esc(peak)}}</span></div>
      <svg id="bars-${{esc(u.key)}}" preserveAspectRatio="none"></svg></div>`;
  }}).join('');
  utilities.forEach(u => drawBars(document.getElementById('bars-' + u.key), u.bars || [], u.color, u.unit));
}}

applyData({initial_data});

async function refreshData() {{
  try {{
    const res = await fetch('data.json', {{cache: 'no-store'}});
    applyData(await res.json());
  }} catch (err) {{
    // Transient fetch failure: keep showing the last good data.
  }}
}}
setInterval(refreshData, REFRESH_MS);

// Bars bake their label colors in at draw time, and their width follows
// the window: redraw from the last data on theme or size changes.
document.addEventListener('themechange', () => {{ if (lastData) applyData(lastData); }});
window.addEventListener('resize', () => {{ if (lastData) applyData(lastData); }});
</script>
</body>
</html>"""
