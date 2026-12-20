"""Renders the Cars page: both Teslas, home charging and the Wall
Connector, and the slow trends.

Two outputs, written by generate_dashboard.py, same pattern as the other
pages: `index.html` (with the first data snapshot embedded so first paint
isn't blank) and `data.json` (refetched every 60 s). Every visible string is
built here in Python and carried in data.json; the page's script only lays
the cards out and draws the charts.
"""

from __future__ import annotations

import json
import statistics
from datetime import date, datetime, timedelta

from energy_report.archive_loader import LOCAL_TZ
from site_shared import favicon, nav, theme
from tire_rotation.rotations import (
    STATUS_DUE_SOON,
    STATUS_LOG_MISMATCH,
    STATUS_NO_ODOMETER,
    STATUS_NOT_LOGGED,
    STATUS_OVERDUE,
)

from cars_dashboard.charging import ASSUMED_CHARGING_EFFICIENCY, PeriodSummary, WallConnectorNow
from cars_dashboard.gas import GAS_TWINS, GasPrice, gas_cost, gas_price_for
from cars_dashboard.fleet import CHARGING_NOW, CHARGING_WORDS, HOME_ZONE, CarStatus
from cars_dashboard.summary import DRAIN_NIGHTS, CarsPage
from cars_dashboard.trends import EFFICIENCY_MIN_MILES

LEVEL_OK = "ok"
LEVEL_CAUTION = "caution"
LEVEL_WARN = "warn"
LEVEL_MUTED = "muted"

# Cost per mile is hidden below this many miles in a period: a few miles
# against a full charge makes a meaningless number.
COST_PER_MILE_MIN_MILES = 100.0

# A charge limit below this gets a warning line on the car's card. The cars
# normally sit at 80%; Irina's was found at 50% (2026-12-15 to 12-18) only
# after it mattered. Keep in step with ha_config's EV_LOW_LIMIT_PCT, which
# drives the matching phone notification (a test checks).
LOW_CHARGE_LIMIT_PCT = 70

# Battery health compares the median of the first and last this-many days.
HEALTH_SMOOTH_DAYS = 7

MINUS = "−"


# --- formatting --------------------------------------------------------------------

def fmt_when(at: datetime, now: datetime) -> str:
    """"2:10 PM" today, "Dec 9, 2:10 PM" otherwise."""
    local = at.astimezone(LOCAL_TZ)
    time = local.strftime("%-I:%M %p")
    if local.date() == now.astimezone(LOCAL_TZ).date():
        return time
    return f"{local:%b} {local.day}, {time}"


def fmt_day(d: date) -> str:
    return f"{d:%b} {d.day}"


def fmt_miles(v: float) -> str:
    return f"{v:,.0f} mi"


def fmt_kwh(v: float) -> str:
    return f"{v:,.1f} kWh" if v < 10 else f"{v:,.0f} kWh"


def fmt_dollars(v: float) -> str:
    return f"${v:,.2f}"


def fmt_signed(v: float, unit: str) -> str:
    sign = "+" if v > 0 else (MINUS if v < 0 else "±")
    return f"{sign}{abs(v):,.0f} {unit}"


# --- cars ---------------------------------------------------------------------------

def awake_text(s: CarStatus, now: datetime) -> str:
    if s.awake is None:
        return "Status unknown"
    if s.awake.state == "on":
        return "Awake"
    return f"Asleep since {fmt_when(s.awake.at_local, now)}"


def location_text(location: str | None) -> str:
    if location is None:
        return "Location unknown"
    if location == HOME_ZONE:
        return "In the carport"
    if location == "not_home":
        return "Away"
    return location.replace("_", " ").title()


def charging_text(s: CarStatus) -> str:
    if s.charging is None:
        return "Charging state unknown"
    words = CHARGING_WORDS.get(s.charging, s.charging.replace("_", " ").capitalize())
    if s.charging not in CHARGING_NOW:
        return words
    parts = [words]
    if s.charger_kw is not None:
        parts.append(f"{s.charger_kw:.1f} kW")
    if s.session_kwh is not None:
        parts.append(f"{s.session_kwh:.1f} kWh added")
    return " · ".join(parts)


def closed_line(s: CarStatus) -> dict:
    if s.open_items:
        return {"text": ", ".join(s.open_items), "level": LEVEL_WARN}
    if s.unknown_items:
        return {"text": "Not all locks and doors have reported", "level": LEVEL_MUTED}
    return {"text": "Locked, everything closed", "level": LEVEL_OK}


def tires_line(s: CarStatus, log_error: bool) -> dict:
    if log_error:
        return {"text": "Tire log unreadable", "level": LEVEL_WARN}
    t = s.tires
    if t is None or t.status == STATUS_NO_ODOMETER:
        return {"text": "Tires: no odometer reading yet", "level": LEVEL_MUTED}
    if t.status == STATUS_NOT_LOGGED:
        return {"text": "Tires: no rotation logged", "level": LEVEL_WARN}
    if t.status == STATUS_LOG_MISMATCH:
        return {"text": "Tires: check the rotation log", "level": LEVEL_WARN}
    remaining = t.miles_remaining or 0.0
    if t.status == STATUS_OVERDUE:
        return {"text": f"Tires: rotation {fmt_miles(-remaining)} overdue", "level": LEVEL_WARN}
    level = LEVEL_CAUTION if t.status == STATUS_DUE_SOON else LEVEL_OK
    return {"text": f"Tires: {fmt_miles(remaining)} to next rotation", "level": level}


def limit_line(s: CarStatus) -> dict | None:
    """A warning when the charge limit is set unusually low; None otherwise (or with no reading)."""
    if s.charge_limit_pct is None or s.charge_limit_pct >= LOW_CHARGE_LIMIT_PCT:
        return None
    return {"text": f"Charge limit {s.charge_limit_pct:.0f}%, below the usual 80%", "level": LEVEL_WARN}


def car_dict(s: CarStatus, now: datetime, log_error: bool) -> dict:
    return {
        "key": s.car.key,
        "label": s.car.label,
        "awake": awake_text(s, now),
        "battery_pct": s.battery_pct,
        "battery": "--" if s.battery_pct is None else f"{s.battery_pct:.0f}%",
        "range": None if s.range_mi is None else f"{fmt_miles(s.range_mi)} range",
        "limit": None if s.charge_limit_pct is None else f"limit {s.charge_limit_pct:.0f}%",
        "limit_pct": s.charge_limit_pct,
        "limit_warning": limit_line(s),
        "charging": charging_text(s),
        "charging_now": s.charging in CHARGING_NOW,
        "location": location_text(s.location),
        "closed": closed_line(s),
        "odometer": None if s.odometer_mi is None else fmt_miles(s.odometer_mi),
        "tires": tires_line(s, log_error),
    }


# --- the Wall Connector ------------------------------------------------------------

WALL_STATUS_WORDS = {
    "charging": "Charging",
    "connected": "Plugged in",
    "not_connected": "Nothing plugged in",
    "ready": "Ready",
    "negotiating": "Starting",
    "charging_finished": "Charge finished",
    "charging_stopped": "Charging stopped",
    "charging_reduced": "Charging (reduced)",
    "waiting_car": "Waiting for the car",
    "error": "Error",
}


def wall_dict(w: WallConnectorNow, now: datetime) -> dict:
    lines = []
    if w.lifetime_kwh is not None:
        lines.append({"label": "Delivered since installed", "value": fmt_kwh(w.lifetime_kwh)})
    if w.voltage is not None:
        lines.append({"label": "Line voltage", "value": f"{w.voltage:.0f} V"})
    if w.handle_temp_f is not None:
        lines.append({"label": "Handle", "value": f"{w.handle_temp_f:.0f}°F"})

    if not w.responding:
        return {"level": LEVEL_WARN, "headline": "Wall Connector not responding", "sub": None, "lines": lines}
    if w.contactor_closed_at is not None:
        sub = []
        if w.session_kwh is not None:
            sub.append(f"{fmt_kwh(w.session_kwh)} this session")
        sub.append(f"delivering since {fmt_when(w.contactor_closed_at, now)}")
        return {
            "level": LEVEL_OK,
            "headline": f"Charging {w.car_label or 'a car'}",
            "sub": " · ".join(sub),
            "lines": lines,
        }
    if w.vehicle_connected:
        headline = f"{w.car_label or 'A car'} plugged in"
    else:
        headline = "Nothing plugged in"
    status = WALL_STATUS_WORDS.get(w.status or "", (w.status or "").replace("_", " ").capitalize() or None)
    level = LEVEL_WARN if w.status == "error" else LEVEL_MUTED
    return {"level": level, "headline": headline, "sub": status, "lines": lines}


# --- the months ---------------------------------------------------------------------

def period_dict(p: PeriodSummary, page: CarsPage) -> dict:
    rows = []
    for car in page.cars:
        c = p.cars[car.key]
        miles_note = f"since {fmt_day(c.miles_from.date())}" if c.miles_from else None
        per_mile = None
        if c.driven_cost is not None and c.miles is not None and c.miles >= COST_PER_MILE_MIN_MILES:
            per_mile = f"{c.driven_cost * 100 / c.miles:.1f}¢/mi"
        efficiency = c.efficiency
        rows.append({
            "key": car.key,
            "label": car.label,
            "miles": "--" if c.miles is None else fmt_miles(c.miles),
            "miles_note": miles_note,
            "kwh": fmt_kwh(c.kwh),
            "cost": "--" if c.cost is None else fmt_dollars(c.cost),
            "per_mile": per_mile or "--",
            "efficiency": "--" if efficiency is None else f"{efficiency * 100:.0f}%",
        })
    total_miles = [p.cars[c.key].miles for c in page.cars]
    rows.append({
        "key": None,
        "label": "Both cars" + (" + unattributed" if p.unattributed_kwh >= 0.05 else ""),
        "miles": "--" if any(m is None for m in total_miles) else fmt_miles(sum(m or 0.0 for m in total_miles)),
        "miles_note": None,
        "kwh": fmt_kwh(p.total_kwh),
        "cost": "--" if p.cost is None else fmt_dollars(p.cost),
        "per_mile": "",
        "efficiency": "",
    })
    return {"label": p.label, "rows": rows, "cost_note": p.cost_note, "estimated": p.estimated,
            "gas": gas_rows(p, page)}


def gas_price_for_period(p: PeriodSummary, page: CarsPage) -> GasPrice:
    """The pump price for a month: as of its last day, or today if it isn't over."""
    last_day = (p.end - timedelta(seconds=1)).date()
    return gas_price_for(min(last_day, page.generated_at.date()))


def fmt_saved(v: float) -> str:
    return fmt_dollars(v) if v >= 0 else MINUS + fmt_dollars(-v)


def gas_rows(p: PeriodSummary, page: CarsPage) -> list[dict]:
    """What each car's miles would have cost in its gas twin, against what
    charging for the same span cost. Only cars with enough miles to mean
    something; a total row when more than one."""
    price = gas_price_for_period(p, page)
    rows: list[dict] = []
    gas_total = electric_total = 0.0
    for car in page.cars:
        c = p.cars[car.key]
        twin = GAS_TWINS.get(car.key)
        if twin is None or c.miles is None or c.miles < COST_PER_MILE_MIN_MILES or c.driven_cost is None:
            continue
        gas = gas_cost(c.miles, twin, price)
        gas_total += gas
        electric_total += c.driven_cost
        rows.append({
            "key": car.key,
            "label": car.label,
            "twin": f"{twin.label} · {twin.mpg:.0f} mpg",
            "gas": fmt_dollars(gas),
            "electric": fmt_dollars(c.driven_cost),
            "saved": fmt_saved(gas - c.driven_cost),
        })
    if len(rows) > 1:
        rows.append({"key": None, "label": "Both cars", "twin": "", "gas": fmt_dollars(gas_total),
                     "electric": fmt_dollars(electric_total), "saved": fmt_saved(gas_total - electric_total)})
    return rows


def gas_note(page: CarsPage) -> str:
    price = gas_price_for(page.generated_at.date())
    twins = "; ".join(
        f"{car.label}: {GAS_TWINS[car.key].label}, {GAS_TWINS[car.key].mpg:.0f} mpg on {GAS_TWINS[car.key].grade}"
        for car in page.cars if car.key in GAS_TWINS
    )
    return (
        f"Gas car: the same miles in a gas equivalent ({twins}; EPA combined) at Salt Lake City's average "
        f"pump price on {fmt_day(price.as_of)} (regular ${price.regular:.2f}, premium ${price.premium:.2f}, AAA). "
        f"Shows once a car has driven {COST_PER_MILE_MIN_MILES:.0f}+ miles in the month. Electric is the "
        "charging over the same span; it leaves out what was charged away from home (none so far)."
    )


def month_notes(page: CarsPage) -> list[str]:
    notes = [
        "Cost is what charging added to the electric bill on Rocky Mountain Power's standard plan "
        "(not TOU), at the tiers it actually landed in; before taxes and fees.",
        f"Cost per mile shows once a car has driven {COST_PER_MILE_MIN_MILES:.0f}+ miles in the month. "
        "Miles start Dec 11, when the odometers were first recorded.",
    ]
    if page.first_metered is not None:
        notes.append(
            f"Charging is measured by the Wall Connector from {fmt_day(page.first_metered.date())}; "
            f"before that it's each car's own battery counter, assuming {ASSUMED_CHARGING_EFFICIENCY:.0%} "
            "charging efficiency. Charging efficiency (battery ÷ wall) shows once a month is mostly measured."
        )
    else:
        notes.append(
            "Charging is estimated from each car's own battery counter, assuming "
            f"{ASSUMED_CHARGING_EFFICIENCY:.0%} charging efficiency, until the Wall Connector's first "
            "hour is recorded. Charging efficiency (battery ÷ wall) shows once a month is mostly measured."
        )
    return notes


# --- trends -------------------------------------------------------------------------

def health_dict(page: CarsPage) -> list[dict]:
    out = []
    for car in page.cars:
        days = page.full_range.get(car.key, [])
        if not days:
            out.append({"key": car.key, "label": car.label, "headline": "No readings yet", "note": None, "points": []})
            continue
        latest = statistics.median(d.value for d in days[-HEALTH_SMOOTH_DAYS:])
        first = statistics.median(d.value for d in days[:HEALTH_SMOOTH_DAYS])
        note = None
        if len(days) >= 2 * HEALTH_SMOOTH_DAYS:
            note = f"{fmt_signed(latest - first, 'mi')} since {fmt_day(days[0].day)} ({first:,.0f})"
        out.append({
            "key": car.key,
            "label": car.label,
            "headline": f"{fmt_miles(latest)} at 100%",
            "note": note,
            "points": [{"day": d.day.isoformat(), "v": round(d.value, 1)} for d in days],
        })
    return out


def drain_dict(page: CarsPage) -> list[dict]:
    out = []
    for car in page.cars:
        stretches = page.parked.get(car.key, [])
        if not stretches:
            headline, note = "No qualifying nights yet", None
        else:
            headline = f"{statistics.median(s.mi_per_day for s in stretches):.1f} mi of range a day"
            note = f"median of {len(stretches)} parked stretch{'es' if len(stretches) != 1 else ''}, last {DRAIN_NIGHTS} nights"
        out.append({
            "key": car.key,
            "label": car.label,
            "headline": headline,
            "note": note,
            "points": [
                {"day": s.start.astimezone(LOCAL_TZ).date().isoformat(), "v": round(s.mi_per_day, 2),
                 "hours": round(s.hours)}
                for s in stretches
            ],
        })
    return out


def efficiency_dict(page: CarsPage) -> dict:
    cars = []
    for car in page.cars:
        cars.append({
            "key": car.key,
            "label": car.label,
            "points": [
                {"week": w.week_start.isoformat(), "mpk": round(w.mi_per_kwh, 2),
                 "temp": None if w.avg_temp_f is None else round(w.avg_temp_f, 1), "miles": round(w.miles)}
                for w in page.efficiency.get(car.key, [])
            ],
        })
    if any(c["points"] for c in cars):
        note = (f"One dot per car per week with {EFFICIENCY_MIN_MILES:.0f}+ miles: miles ÷ kWh from the wall "
                "that week (so charging losses are included), against the car's average outside temperature.")
    else:
        note = (f"Starts after a car's first full week (Monday to Sunday) with {EFFICIENCY_MIN_MILES:.0f}+ miles; "
                "odometer recording began Dec 11.")
    return {"cars": cars, "note": note}


def daily_dict(page: CarsPage) -> dict:
    return {
        "days": [
            {"day": d.day.isoformat(), "v": [round(d.by_car.get(c.key, 0.0), 2) for c in page.cars],
             "u": round(d.unattributed, 2), "est": d.estimated}
            for d in page.daily
        ],
    }


# --- the whole page ----------------------------------------------------------------

def data_dict(page: CarsPage) -> dict:
    now = page.generated_at
    return {
        "generated_at": now.isoformat(),
        "series": [{"key": c.key, "label": c.label, "var": c.css_var} for c in page.cars],
        "cars": [car_dict(s, now, page.tire_log_error) for s in page.statuses],
        "wall": wall_dict(page.wall, now),
        "months": [period_dict(page.this_month, page), period_dict(page.last_month, page)],
        "month_notes": month_notes(page),
        "gas_note": gas_note(page),
        "daily": daily_dict(page),
        "health": health_dict(page),
        "drain": drain_dict(page),
        "efficiency": efficiency_dict(page),
    }


def render_data_json(page: CarsPage) -> str:
    return json.dumps(data_dict(page))


def _car_color_vars(page: CarsPage) -> str:
    light = ";".join(f"{c.css_var}:{c.color_light}" for c in page.cars)
    dark = ";".join(f"{c.css_var}:{c.color_dark}" for c in page.cars)
    return (
        f":root{{{light}}}\n"
        f"@media (prefers-color-scheme: dark){{:root{{{dark}}}}}\n"
        f':root[data-theme="dark"]{{{dark}}}\n'
        f':root[data-theme="light"]{{{light}}}'
    )


STYLE = """
:root{--r:16px;--gap:16px}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--text);padding:3vh 3vw;display:flex;flex-direction:column;gap:var(--gap)}
h1{font-size:min(4vw,28px);font-weight:800}
h2{font-size:14px;color:var(--muted);text-transform:uppercase;letter-spacing:.6px;font-weight:700}
.generated-at,.note{font-size:12px;color:var(--muted)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:var(--gap)}
.card{background:var(--card);border-radius:var(--r);padding:18px 20px;display:flex;flex-direction:column;gap:10px}
.card-head{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.card-title{font-size:15px;font-weight:800;display:flex;align-items:center;gap:8px}
.swatch{width:10px;height:10px;border-radius:3px;display:inline-block;flex:none}
.battery-row{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.big{font-size:min(7vw,40px);font-weight:800;line-height:1}
.bar{position:relative;height:10px;background:var(--bg);border-radius:5px;overflow:hidden}
.bar .fill{position:absolute;left:0;top:0;bottom:0;border-radius:5px}
.bar .limit{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--text);opacity:.6}
.lines{display:flex;flex-direction:column;gap:5px;font-size:14px;border-top:1px solid var(--bg);padding-top:8px}
.ok{color:var(--text)}
.ok::before{content:"\\2713  ";color:var(--muted)}
.caution{color:var(--caution);font-weight:700}
.caution::before{content:"\\25B2  "}
.warn{color:var(--warn);font-weight:700}
.warn::before{content:"\\25CF  "}
.muted{color:var(--muted)}
.row{display:flex;justify-content:space-between;gap:10px;font-size:14px}
.row .label{color:var(--muted)}
.row .value{font-weight:700}
table{width:100%;border-collapse:collapse;font-size:14px}
th{font-size:12px;color:var(--muted);font-weight:600;text-align:right;padding:4px 6px}
th:first-child,td:first-child{text-align:left}
td{padding:6px;text-align:right;border-top:1px solid var(--bg);font-variant-numeric:tabular-nums}
td .note{display:block;font-weight:400}
tr.total td{font-weight:800}
table.gas{margin-top:8px}
.month-label{font-size:13px;font-weight:700;margin-top:6px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px}
.legend span{display:flex;align-items:center;gap:6px}
.chart-head{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}
.chart-title{font-size:14px;font-weight:700}
.stat{font-size:14px}
.stat b{font-size:16px}
svg.chart{width:100%;display:block;overflow:visible}
svg.chart text{font-size:11px;fill:var(--muted)}
.grid-charging{grid-template-columns:1fr 2fr}
@media(max-width:900px){.grid2,.grid-charging{grid-template-columns:1fr}}
"""

SCRIPT = """
const REFRESH_MS = 60000;
let lastData = null;

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
}
function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
function swatch(v) { return `<span class="swatch" style="background:var(${v})"></span>`; }
function fmtDay(iso) {
  return new Date(iso + 'T12:00:00').toLocaleDateString([], {month: 'short', day: 'numeric'});
}
function line(item) { return `<div class="${esc(item.level)}">${esc(item.text)}</div>`; }

function carCard(c, series) {
  const s = series.find(x => x.key === c.key);
  const pct = c.battery_pct == null ? 0 : Math.max(0, Math.min(100, c.battery_pct));
  const limit = c.limit_pct == null ? '' : `<div class="limit" style="left:calc(${c.limit_pct}% - 1px)"></div>`;
  const extra = [c.range, c.limit].filter(Boolean).map(esc).join(' \\u00b7 ');
  return `<div class="card">
    <div class="card-head"><span class="card-title">${swatch(s.var)}${esc(c.label)}</span><span class="note">${esc(c.awake)}</span></div>
    <div class="battery-row"><span class="big">${esc(c.battery)}</span><span class="note">${extra}</span></div>
    <div class="bar"><div class="fill" style="width:${pct}%;background:var(${s.var})"></div>${limit}</div>
    <div class="lines">
      ${c.limit_warning ? line(c.limit_warning) : ''}
      <div class="${c.charging_now ? 'ok' : 'muted'}">${esc(c.charging)}</div>
      <div class="muted">${esc(c.location)}${c.odometer ? ' \\u00b7 ' + esc(c.odometer) : ''}</div>
      ${line(c.closed)}
      ${line(c.tires)}
    </div>
  </div>`;
}

function wallCard(w) {
  const rows = (w.lines || []).map(l => `<div class="row"><span class="label">${esc(l.label)}</span><span class="value">${esc(l.value)}</span></div>`).join('');
  return `<div class="card">
    <div class="card-head"><span class="card-title">Wall Connector</span></div>
    <div class="${esc(w.level)}" style="font-size:20px;font-weight:800">${esc(w.headline)}</div>
    ${w.sub ? `<div class="note">${esc(w.sub)}</div>` : ''}
    <div class="lines">${rows}</div>
  </div>`;
}

function gasTable(rows, series) {
  if (!rows.length) return '';
  const head = '<tr><th>Same miles in a gas car</th><th>Gas</th><th>Electric</th><th>Saved</th></tr>';
  const body = rows.map(r => {
    const s = series.find(x => x.key === r.key);
    const name = (s ? swatch(s.var) + ' ' : '') + esc(r.label) + (r.twin ? `<span class="note">${esc(r.twin)}</span>` : '');
    return `<tr class="${r.key ? '' : 'total'}"><td>${name}</td><td>${esc(r.gas)}</td><td>${esc(r.electric)}</td><td>${esc(r.saved)}</td></tr>`;
  }).join('');
  return `<table class="gas">${head}${body}</table>`;
}

function monthsCard(months, notes, series) {
  const head = '<tr><th></th><th>Miles</th><th>Charged</th><th>Cost</th><th>Per mile</th><th>Charging efficiency</th></tr>';
  const body = months.map(m => {
    const rows = m.rows.map(r => {
      const s = series.find(x => x.key === r.key);
      const name = s ? swatch(s.var) + ' ' + esc(r.label) : esc(r.label);
      const miles = esc(r.miles) + (r.miles_note ? `<span class="note">${esc(r.miles_note)}</span>` : '');
      return `<tr class="${r.key ? '' : 'total'}"><td>${name}</td><td>${miles}</td><td>${esc(r.kwh)}</td><td>${esc(r.cost)}</td><td>${esc(r.per_mile)}</td><td>${esc(r.efficiency)}</td></tr>`;
    }).join('');
    const sub = [m.estimated ? 'partly estimated' : null, m.cost_note].filter(Boolean).join(' \\u00b7 ');
    return `<div class="month-label">${esc(m.label)}${sub ? ` <span class="note">${esc(sub)}</span>` : ''}</div><table>${head}${rows}</table>${gasTable(m.gas || [], series)}`;
  }).join('');
  return `<div class="card"><h2>Home charging</h2>${body}<div class="note">${notes.map(esc).join('<br>')}</div></div>`;
}

function legend(series, extra) {
  const items = series.map(s => `<span>${swatch(s.var)}${esc(s.label)}</span>`);
  if (extra) items.push(extra);
  return `<div class="legend">${items.join('')}</div>`;
}

// --- charts: one y-axis each; text in muted ink; the cars' colors on marks only.

function drawDaily(svg, daily, series) {
  const W = svg.clientWidth || 600, H = 120, padB = 16, padT = 6;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const days = daily.days || [];
  const totals = days.map(d => d.v.reduce((a, b) => a + b, 0) + d.u);
  const maxV = Math.max(1, ...totals);
  const slot = W / Math.max(days.length, 1), barW = Math.max(3, slot * 0.7);
  const scale = (H - padB - padT) / maxV;
  const muted = cssVar('--muted'), surface = cssVar('--card');
  let html = '';
  days.forEach((d, i) => {
    const x = i * slot + (slot - barW) / 2;
    let y = H - padB;
    const parts = d.v.map((v, k) => [v, `var(${series[k].var})`, series[k].label]);
    if (d.u > 0) parts.push([d.u, muted, 'Unattributed']);
    const tip = `${fmtDay(d.day)}: ` + parts.filter(p => p[0] > 0.05).map(p => `${p[2]} ${p[0].toFixed(1)} kWh`).join(', ') + (d.est ? ' (estimated)' : '');
    parts.forEach(([v, fill]) => {
      if (v <= 0.05) return;
      const h = v * scale;
      y -= h;
      html += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="2" style="fill:${fill}" stroke="${surface}" stroke-width="1"/>`;
    });
    html += `<rect x="${(i * slot).toFixed(1)}" y="0" width="${slot.toFixed(1)}" height="${H - padB}" fill="transparent"><title>${esc(totals[i] > 0.05 ? tip : fmtDay(d.day) + ': no charging')}</title></rect>`;
  });
  if (days.length) {
    html += `<text x="0" y="${H - 2}">${fmtDay(days[0].day)}</text><text x="${W}" y="${H - 2}" text-anchor="end">${fmtDay(days[days.length - 1].day)}</text>`;
    html += `<text x="0" y="${padT + 8}">${maxV.toFixed(0)} kWh</text>`;
  }
  svg.innerHTML = html;
}

// x: dates (ISO strings) or numbers; one shared y. Lines (2px) or dots (8px, ringed).
function drawXY(svg, sets, opts) {
  const W = svg.clientWidth || 600, H = opts.height || 140, padL = 34, padR = opts.padR || 8, padT = 8, padB = 18;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const xs = [], ys = [];
  sets.forEach(s => s.points.forEach(p => { xs.push(opts.x(p)); ys.push(opts.y(p)); }));
  if (!xs.length) {
    svg.setAttribute('viewBox', `0 0 ${W} 24`);
    svg.innerHTML = `<text x="0" y="16">${esc(opts.empty || 'No data yet')}</text>`;
    return;
  }
  let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (opts.yZero) y0 = 0;
  if (x1 === x0) { x0 -= 1; x1 += 1; }
  const yPad = (y1 - y0) * 0.1 || 1; y0 = opts.yZero ? 0 : y0 - yPad; y1 += yPad;
  const X = v => padL + (v - x0) / (x1 - x0) * (W - padL - padR);
  const Y = v => padT + (1 - (v - y0) / (y1 - y0)) * (H - padT - padB);
  const surface = cssVar('--card');
  let html = '';
  [y0, (y0 + y1) / 2, y1].forEach(v => {
    html += `<line x1="${padL}" x2="${W - padR}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" stroke="var(--bg)" stroke-width="1"/>`;
    html += `<text x="${padL - 4}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${opts.yFmt(v)}</text>`;
  });
  html += `<text x="${padL}" y="${H - 2}">${esc(opts.xFmt(x0))}</text><text x="${W - padR}" y="${H - 2}" text-anchor="end">${esc(opts.xFmt(x1))}</text>`;
  sets.forEach(s => {
    const color = `var(${s.var})`;
    const pts = s.points.map(p => [X(opts.x(p)), Y(opts.y(p)), p]);
    if (opts.kind === 'line' && pts.length > 1) {
      html += `<polyline points="${pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ')}" fill="none" style="stroke:${color}" stroke-width="2" stroke-linejoin="round"/>`;
      const last = pts[pts.length - 1];
      if (opts.endLabel) html += `<text x="${(last[0] + 6).toFixed(1)}" y="${(last[1] + 4).toFixed(1)}" style="fill:var(--text)">${esc(opts.endLabel(s, last[2]))}</text>`;
    }
    pts.forEach(([x, y, p]) => {
      if (opts.kind !== 'line') html += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" style="fill:${color}" stroke="${surface}" stroke-width="2"/>`;
      html += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="9" fill="transparent"><title>${esc(s.label + ': ' + opts.tip(p))}</title></circle>`;
    });
  });
  svg.innerHTML = html;
}

function trendsHtml(d) {
  const health = d.health.map(h => `<div class="stat">${swatch(d.series.find(s => s.key === h.key).var)} ${esc(h.label)}: <b>${esc(h.headline)}</b> ${h.note ? `<span class="note">${esc(h.note)}</span>` : ''}</div>`).join('');
  const drain = d.drain.map(h => `<div class="stat">${swatch(d.series.find(s => s.key === h.key).var)} ${esc(h.label)}: <b>${esc(h.headline)}</b> ${h.note ? `<span class="note">${esc(h.note)}</span>` : ''}</div>`).join('');
  return `
  <div class="card">
    <div class="chart-head"><span class="chart-title">Charging per day, last 30 days</span>${legend(d.series, `<span>${'<span class="swatch" style="background:var(--muted)"></span>'}Unattributed</span>`)}</div>
    <svg class="chart" id="chart-daily" preserveAspectRatio="none"></svg>
  </div>
  <div class="grid2">
    <div class="card">
      <div class="chart-title">Battery health: estimated range at 100%</div>
      ${health}
      <svg class="chart" id="chart-health"></svg>
      <div class="note">Daily median of rated range \\u00f7 charge level, from readings at 40%+ charge. A trend over months, not a capacity test.</div>
    </div>
    <div class="card">
      <div class="chart-title">Drain while parked at home</div>
      ${drain}
      <svg class="chart" id="chart-drain"></svg>
      <div class="note">Range lost per day over stretches parked in the carport overnight, not charging or driven, from the last reading before 10 PM to the car's next reading after 7 AM.</div>
    </div>
  </div>
  <div class="card">
    <div class="chart-head"><span class="chart-title">Driving efficiency vs. outside temperature</span>${legend(d.series)}</div>
    <svg class="chart" id="chart-eff"></svg>
    <div class="note">${esc(d.efficiency.note)}</div>
  </div>`;
}

function applyData(d) {
  lastData = d;
  document.getElementById('generated-at').textContent =
    'Updated ' + new Date(d.generated_at).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'});
  document.getElementById('cars').innerHTML = d.cars.map(c => carCard(c, d.series)).join('');
  document.getElementById('charging').innerHTML = wallCard(d.wall) + monthsCard(d.months, d.month_notes.concat([d.gas_note]), d.series);
  document.getElementById('trends').innerHTML = trendsHtml(d);

  const bySeries = list => list.map(h => ({...h, var: d.series.find(s => s.key === h.key).var}));
  drawDaily(document.getElementById('chart-daily'), d.daily, d.series);
  const dayX = p => new Date(p.day + 'T12:00:00').getTime();
  drawXY(document.getElementById('chart-health'), bySeries(d.health), {
    kind: 'line', x: dayX, y: p => p.v, padR: 48,
    xFmt: v => new Date(v).toLocaleDateString([], {month: 'short', day: 'numeric'}),
    yFmt: v => v.toFixed(0), tip: p => `${fmtDay(p.day)}, ${p.v.toFixed(0)} mi`,
    endLabel: s => s.label.split("'")[0], empty: 'No readings yet',
  });
  drawXY(document.getElementById('chart-drain'), bySeries(d.drain), {
    kind: 'dot', x: dayX, y: p => p.v, yZero: true,
    xFmt: v => new Date(v).toLocaleDateString([], {month: 'short', day: 'numeric'}),
    yFmt: v => v.toFixed(1), tip: p => `night of ${fmtDay(p.day)}, ${p.v.toFixed(2)} mi/day over ${p.hours} h`,
    empty: 'No qualifying nights yet',
  });
  const effSets = bySeries(d.efficiency.cars).map(s => ({...s, points: s.points.filter(p => p.temp != null)}));
  drawXY(document.getElementById('chart-eff'), effSets, {
    kind: 'dot', x: p => p.temp, y: p => p.mpk, height: 150,
    xFmt: v => v.toFixed(0) + '\\u00b0F', yFmt: v => v.toFixed(1),
    tip: p => `week of ${fmtDay(p.week)}, ${p.mpk.toFixed(2)} mi/kWh at ${p.temp.toFixed(0)}\\u00b0F, ${p.miles} mi`,
    empty: 'Not enough driving recorded yet',
  });
}

async function refreshData() {
  try {
    const res = await fetch('data.json', {cache: 'no-store'});
    applyData(await res.json());
  } catch (err) {
    // Transient fetch failure: keep showing the last good data.
  }
}
setInterval(refreshData, REFRESH_MS);
// Charts bake sizes and the surface color in at draw time: redraw on theme or size changes.
document.addEventListener('themechange', () => { if (lastData) applyData(lastData); });
window.addEventListener('resize', () => { if (lastData) applyData(lastData); });
"""


def render_html(page: CarsPage) -> str:
    # `</` can't appear inside the inline script; guard since labels are free text.
    initial = json.dumps(data_dict(page)).replace("</", "<\\/")
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"UTF-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
        "<title>Cars</title>\n"
        f"{favicon.render_favicon_links()}\n{theme.render_theme_bootstrap_script()}\n"
        f"<style>\n{theme.render_theme_style_block()}\n{_car_color_vars(page)}\n{nav.NAV_STYLE}\n{STYLE}</style>\n"
        "</head>\n<body>\n\n"
        f"{nav.render_nav_html('cars')}\n{nav.render_swipe_nav_script('cars')}\n\n"
        "<div>\n  <h1>Cars</h1>\n  <div class=\"generated-at\" id=\"generated-at\"></div>\n</div>\n\n"
        "<div class=\"grid2\" id=\"cars\"></div>\n"
        "<div class=\"grid2 grid-charging\" id=\"charging\"></div>\n"
        "<div id=\"trends\" style=\"display:flex;flex-direction:column;gap:var(--gap)\"></div>\n\n"
        f"<script>\n{SCRIPT}\napplyData({initial});\n</script>\n</body>\n</html>"
    )
