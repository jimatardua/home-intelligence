"""Renders the RMP cost-comparison report as a static HTML page.

Mirrors ~/Developer/infrastructure's `generate_local_bw_dashboard.py`
conventions exactly (same CSS custom properties, KPI-card grid, dark header
bar, tab-button pattern, CDN Chart.js pinned with SRI, meta-refresh instead
of JS polling) so this fits the same visual language as the existing
bandwidth dashboards, without sharing a template module (matching that
project's own precedent -- no shared template code between similar
generator scripts there either).

Unlike the bandwidth dashboard (which re-fetches/re-scales the same charts
across client-side view switches), this report's numbers are entirely
precomputed server-side each run -- the "tabs" here just show/hide
pre-rendered blocks; there is no client-side recomputation of dollar
amounts at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import json

from site_shared import favicon, nav, theme

from .archive_loader import LOCAL_TZ
from .disaggregation import AC_ESTIMATED_KW
from .plan_comparison import PlanMonth

# Pinned exactly to match the reference bandwidth dashboards -- same CDN
# versions and SRI hashes, copied verbatim so a browser that already
# cached them for those pages doesn't need a second download.
_CHARTJS_SCRIPT = (
    '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.5.1" '
    'integrity="sha384-jb8JQMbMoBUzgWatfe6COACi2ljcDdZQ2OxczGA3bGNeWe+6DChMTBJemed7ZnvJ" '
    'crossorigin="anonymous"></script>'
)
_CHARTJS_DATE_ADAPTER_SCRIPT = (
    '<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3.0.0" '
    'integrity="sha384-cVMg8E3QFwTvGCDuK+ET4PD341jF3W8nO1auiXfuZNQkzbUUiBGLsIQUE+b1mxws" '
    'crossorigin="anonymous"></script>'
)

# Baked in for the same reason cigar_dashboard/render.py's RESET_INSTRUCTIONS
# is: one source of truth here rather than only in the docs, since this is
# the moment someone actually needs it. The exact, doc-confirmed fix for the
# real 11-day incident -- see docs/rmp-integration.md's "Real incident".
RMP_RESET_INSTRUCTIONS = "Settings -> Devices & Services -> Rocky Mountain Power -> (menu) -> Reload"


@dataclass(frozen=True)
class DailyBreakdown:
    d: date
    ac_kwh: float
    ev_kwh: float
    other_kwh: float
    onpeak_kwh: float
    offpeak_kwh: float
    hours_present: int
    hours_expected: int
    avg_outdoor_temp_f: float | None = None
    avg_carport_temp_f: float | None = None


@dataclass(frozen=True)
class LeverRow:
    name: str
    annual_impact_dollars: float | None
    pending: bool
    note: str


@dataclass(frozen=True)
class RmpSyncHealth:
    """Mirrors cigar_dashboard/govee_history.py's CollectorHealth exactly --
    same is_problem/status shape, applied to the RMP custom integration's
    daily-sync entities instead of govee_collector's BLE watchdog. See
    custom_components/rocky_mountain_power/health.py for the ok/stale/stuck
    decision logic this reflects."""

    is_problem: bool
    status: str | None  # "ok" / "stale" / "stuck", or None if genuinely unknown
    hours_since_last_sync: float | None


@dataclass(frozen=True)
class ReportContext:
    generated_at: datetime
    data_as_of: datetime | None
    day_count: int
    date_range_start: date | None
    date_range_end: date | None
    hour_coverage_pct: float
    seasons_observed: frozenset[str]
    maturity_tier: str  # "insufficient" | "early" | "seasonal"

    observed_schedule1_cost: float
    observed_tou_cost: float

    # None when the maturity gate hasn't cleared for that season/tier yet.
    summer_monthly_projection: tuple[float, float] | None
    summer_annual_projection: tuple[float, float] | None
    winter_available: bool

    sensitivity_rows: list[LeverRow]
    daily_breakdown: list[DailyBreakdown]
    tariff_effective_date: date
    guarantee_note: str = (
        "RMP guarantees TOU costs won't exceed standard-plan costs by more than "
        "10% in the first 12 months of enrollment (credited back) -- a real "
        "safety net not reflected in the numbers above."
    )
    rmp_sync_health: RmpSyncHealth = field(
        default_factory=lambda: RmpSyncHealth(is_problem=False, status=None, hours_since_last_sync=None)
    )

    # Latest calendar month actually present in the data (not wall-clock
    # today -- see generate_report.py's _current_month_snapshot()),
    # unscaled. A second, independent axis from the observed/monthly-
    # projection/annual-projection tabs below: this toggle is about window
    # size (cumulative vs. one month), not observed-vs-projected.
    current_month_schedule1_cost: float = 0.0
    current_month_tou_cost: float = 0.0
    current_month_label: str = "No data yet"
    current_month_days_observed: int = 0
    current_month_days_in_calendar_month: int = 0

    # Month by month: standard vs. TOU as used vs. TOU with charging moved
    # off-peak (plan_comparison.py). Empty until there's data.
    plan_months: list[PlanMonth] = field(default_factory=list)


def _fmt_money(v: float) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def _fmt_maybe_money(v: float | None) -> str:
    return _fmt_money(v) if v is not None else "N/A"


def _diff_card_content(standard_cost: float, tou_cost: float) -> tuple[str, str, str, float]:
    """(heading, css_class, sub_text, diff) for a standard-vs-TOU diff KPI
    card. Shared by the cumulative and latest-month KPI panels -- same
    comparison logic, just a different cost window; the sub-text is
    generic enough ("over this window") to read correctly for either."""
    diff = tou_cost - standard_cost
    if diff > 0:
        return "Estimated TOU Penalty", "impact-neg", "TOU would have cost this much more over this window", diff
    if diff < 0:
        return "Estimated TOU Savings", "impact-pos", "TOU would have saved this much over this window", diff
    return "No Difference", "", "TOU and standard costs were identical over this window", diff


def _kpi_row_html(
    tab_id: str,
    active: bool,
    standard_label: str,
    standard_cost: float,
    standard_sub: str,
    tou_label: str,
    tou_cost: float,
    tou_sub: str,
) -> str:
    """One three-card KPI panel (standard / TOU / diff), as a tabpanel
    toggled by the Cumulative/Latest-month buttons above it. Both panels
    are fully precomputed server-side, same as every other tab on this
    page -- see this module's docstring on why there's no client-side
    dollar-amount recomputation anywhere here."""
    diff_heading, diff_class, diff_sub, diff = _diff_card_content(standard_cost, tou_cost)
    active_cls = " active" if active else ""
    return f"""<div class="kpi-row tabpanel{active_cls}" id="{tab_id}" data-scope="cost">
  <div class="kpi standard">
    <div class="kpi-label">{standard_label}</div>
    <div class="kpi-value">{_fmt_money(standard_cost)}</div>
    <div class="kpi-sub">{standard_sub}</div>
  </div>
  <div class="kpi tou">
    <div class="kpi-label">{tou_label}</div>
    <div class="kpi-value">{_fmt_money(tou_cost)}</div>
    <div class="kpi-sub">{tou_sub}</div>
  </div>
  <div class="kpi diff">
    <div class="kpi-label">{diff_heading}</div>
    <div class="kpi-value {diff_class}">{_fmt_money(abs(diff))}</div>
    <div class="kpi-sub">{diff_sub}</div>
  </div>
</div>"""


def _rmp_health_message(health: RmpSyncHealth) -> str:
    """Mirrors cigar_dashboard/render.py's _health_message() shape, for the
    RMP integration's own daily-sync entities instead of the BLE watchdog.
    Unlike that function, this one has an explicit "ok" case -- the banner
    hides this text via display:none whenever it's not needed, but the
    markup itself should still say something true, not just something
    harmless, since it's easy to go looking at raw HTML while debugging
    (as happened live while verifying this very feature)."""
    if health.status == "stuck":
        return (
            "Rocky Mountain Power sync hasn't succeeded in over 2 days -- "
            "automatic daily retries have failed. Manual reset needed:"
        )
    if health.status == "stale":
        hours = health.hours_since_last_sync
        age = f"{hours:.0f}h" if hours is not None else "a while"
        return f"No successful RMP sync in {age} -- the integration is retrying automatically."
    if health.status == "ok":
        return "RMP sync is healthy."
    return "RMP sync health unknown -- entity data missing or unavailable."


def _maturity_label(tier: str) -> str:
    return {
        "insufficient": "Insufficient data for any projection yet",
        "early": "Early signal -- single season only",
        "seasonal": "Seasonal comparison available",
    }.get(tier, tier)


def _sensitivity_table_html(rows: list[LeverRow]) -> str:
    body_rows = []
    for r in rows:
        if r.pending:
            value_html = f'<span class="muted">{r.note}</span>'
        elif r.annual_impact_dollars is None:
            value_html = f'<span class="muted">{r.note}</span>'
        else:
            cls = "impact-pos" if r.annual_impact_dollars >= 0 else "impact-neg"
            value_html = f'<span class="{cls}">{_fmt_money(r.annual_impact_dollars)}</span>'
        body_rows.append(f"<tr><td>{r.name}</td><td>{value_html}</td></tr>")
    return (
        '<table class="sensitivity"><thead><tr><th>Change</th><th>Annual impact</th></tr>'
        f"</thead><tbody>{''.join(body_rows)}</tbody></table>"
    )


def _saved_html(standard: float, other: float) -> str:
    """What `other` saves against `standard`, green; a loss red with a minus."""
    saved = standard - other
    cls = "impact-pos" if saved >= 0 else "impact-neg"
    return f'<span class="{cls}">{_fmt_money(saved)}</span>'


def _plan_months_html(months: list[PlanMonth]) -> str:
    """The month-by-month table, a total row when there's more than one
    month, and a note naming the charging that landed on-peak. Columns
    marked "opt" drop out on a phone (kWh, on-peak kWh, TOU as used: the
    note and the KPI cards above carry those), so the standard plan, TOU
    with charging off-peak and the saving fit at 375 px."""
    if not months:
        return '<p class="muted">No months of data yet.</p>'

    def row(label: str, kwh: float, ev_on: float, std: float, tou: float, shifted: float, cls: str = "") -> str:
        return (
            f'<tr{cls}><td>{label}</td><td class="opt">{kwh:,.0f}</td><td class="opt">{ev_on:,.0f}</td>'
            f'<td>{_fmt_money(std)}</td><td class="opt">{_fmt_money(tou)}</td><td>{_fmt_money(shifted)}</td>'
            f"<td>{_saved_html(std, shifted)}</td></tr>"
        )

    body = []
    for m in months:
        label = m.label + (f' <span class="muted">({m.days_observed} of {m.days_in_month} days)</span>' if m.partial else "")
        body.append(row(label, m.total_kwh, m.ev_onpeak_kwh, m.standard, m.tou, m.tou_ev_offpeak))
    if len(months) > 1:
        body.append(
            row(
                "Total",
                sum(m.total_kwh for m in months),
                sum(m.ev_onpeak_kwh for m in months),
                sum(m.standard for m in months),
                sum(m.tou for m in months),
                sum(m.tou_ev_offpeak for m in months),
                ' class="total"',
            )
        )

    ev_on = sum(m.ev_onpeak_kwh for m in months)
    on_peak_cost = sum(m.tou - m.tou_ev_offpeak for m in months)
    note = (
        f"{ev_on:,.0f} kWh of car charging fell in TOU's on-peak window (weekdays 6-10 pm) even though "
        f"both cars are scheduled to charge off-peak; on TOU that charging cost {_fmt_money(on_peak_cost)} "
        "more than it would have off-peak. The last two columns assume every charge waits for off-peak."
        if ev_on >= 0.5
        else "No car charging fell in TOU's on-peak window (weekdays 6-10 pm)."
    )
    return (
        '<div class="table-scroll"><table class="sensitivity plans"><thead><tr>'
        '<th>Month</th><th class="opt">kWh</th><th class="opt">Charging on-peak (kWh)</th><th>Standard</th>'
        '<th class="opt">TOU as used</th><th>TOU, charging off-peak</th><th>Saved vs. standard</th>'
        f"</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
        f'<p class="muted" style="margin-top:10px;font-size:12px">{note} Customer charge included, taxes and '
        "fees not; partial months are as observed, not scaled.</p>"
    )


def _chart_series(daily: list[DailyBreakdown]) -> dict:
    labels = [d.d.isoformat() for d in daily]
    return {
        "labels": labels,
        "ac": [round(d.ac_kwh, 2) for d in daily],
        "ev": [round(d.ev_kwh, 2) for d in daily],
        "other": [round(d.other_kwh, 2) for d in daily],
        "onpeak": [round(d.onpeak_kwh, 2) for d in daily],
        "offpeak": [round(d.offpeak_kwh, 2) for d in daily],
        "coverage_pct": [
            round(100 * d.hours_present / d.hours_expected, 1) if d.hours_expected else None
            for d in daily
        ],
        "total": [round(d.ac_kwh + d.ev_kwh + d.other_kwh, 2) for d in daily],
        "ac_hours": [round(d.ac_kwh / AC_ESTIMATED_KW, 1) for d in daily],
        "temp_f": [
            round(d.avg_outdoor_temp_f, 1) if d.avg_outdoor_temp_f is not None else None
            for d in daily
        ],
        "temp_f_south": [
            round(d.avg_carport_temp_f, 1) if d.avg_carport_temp_f is not None else None
            for d in daily
        ],
    }


def render_report(ctx: ReportContext) -> str:
    data_as_of_str = (
        ctx.data_as_of.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M %Z")
        if ctx.data_as_of
        else "no data yet"
    )
    date_range_str = (
        f"{ctx.date_range_start.isoformat()} to {ctx.date_range_end.isoformat()}"
        if ctx.date_range_start and ctx.date_range_end
        else "no data yet"
    )
    seasons_str = ", ".join(sorted(ctx.seasons_observed)) if ctx.seasons_observed else "none"

    cumulative_kpi_html = _kpi_row_html(
        tab_id="tab-cost-cumulative",
        active=True,
        standard_label="Standard plan (observed)",
        standard_cost=ctx.observed_schedule1_cost,
        standard_sub="Exact cost for the hours of data collected so far",
        tou_label="Time-of-Use (observed)",
        tou_cost=ctx.observed_tou_cost,
        tou_sub="Same hours, TOU rates",
    )
    month_kpi_html = _kpi_row_html(
        tab_id="tab-cost-month",
        active=False,
        standard_label=f"Standard plan ({ctx.current_month_label})",
        standard_cost=ctx.current_month_schedule1_cost,
        standard_sub=(
            f"{ctx.current_month_days_observed} of {ctx.current_month_days_in_calendar_month} day(s) "
            "observed -- partial month, not scaled"
        ),
        tou_label=f"Time-of-Use ({ctx.current_month_label})",
        tou_cost=ctx.current_month_tou_cost,
        tou_sub="Same days, TOU rates",
    )

    summer_monthly = ctx.summer_monthly_projection
    summer_annual = ctx.summer_annual_projection

    winter_projection_note = (
        "Insufficient winter data -- winter costs will appear once October-May "
        "usage has been collected."
        if not ctx.winter_available
        else ""
    )

    series = _chart_series(ctx.daily_breakdown)
    sensitivity_html = _sensitivity_table_html(ctx.sensitivity_rows)
    plan_months_html = _plan_months_html(ctx.plan_months)

    health_banner_display = "flex" if ctx.rmp_sync_health.is_problem else "none"
    health_banner_message = _rmp_health_message(ctx.rmp_sync_health)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="refresh" content="3600">
<title>RMP: Standard vs. Time-of-Use</title>
{favicon.render_favicon_links()}
{theme.render_theme_bootstrap_script()}
{_CHARTJS_SCRIPT}
{_CHARTJS_DATE_ADAPTER_SCRIPT}
<style>
{theme.render_theme_style_block()}
:root{{--header:#1a1a2e;--gap:14px;--r:10px}}
{nav.NAV_STYLE}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--text)}}
.wrap{{max-width:1000px;margin:0 auto;padding:var(--gap)}}
header{{background:var(--header);color:#fff;padding:16px 24px;border-radius:var(--r);margin-bottom:var(--gap);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}}
header h1{{font-size:18px;font-weight:700}}
header .meta{{font-size:12px;color:rgba(255,255,255,.55)}}
.banner{{background:var(--card);border-radius:var(--r);padding:14px 20px;box-shadow:0 1px 4px rgba(0,0,0,.08);margin-bottom:var(--gap);font-size:13px}}
.banner .tier{{font-weight:700;color:var(--accent)}}
.health-banner{{background:var(--card);border:1px solid var(--warn);border-radius:var(--r);padding:14px 20px;margin-bottom:var(--gap);display:flex;flex-direction:column;gap:8px}}
.health-banner-message{{color:var(--warn);font-weight:700;font-size:14px}}
.health-banner-fix{{background:var(--bg);border-radius:8px;padding:10px 12px;margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;color:var(--text);white-space:pre-wrap;overflow-x:auto}}
.kpi-row{{display:grid;grid-template-columns:repeat(3,1fr);gap:var(--gap);margin-bottom:var(--gap)}}
.kpi{{background:var(--card);border-radius:var(--r);padding:16px 20px;box-shadow:0 1px 4px rgba(0,0,0,.08);border-top:4px solid var(--accent)}}
.kpi.tou{{--accent:#7c3aed}}.kpi.diff{{--accent:#d97706}}
.kpi-label{{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.6px;margin-bottom:4px}}
.kpi-value{{font-size:26px;font-weight:800;margin-bottom:2px}}
.kpi-sub{{font-size:12px;color:var(--muted);margin-top:4px}}
.tabs{{display:flex;gap:2px;margin-bottom:var(--gap)}}
.tab{{padding:7px 18px;border-radius:6px;font-size:13px;font-weight:600;cursor:pointer;background:#e2e6ea;color:var(--muted);border:none}}
.tab.active{{background:var(--header);color:#fff}}
.tabpanel{{display:none}}
.tabpanel.active{{display:block}}
.kpi-row.tabpanel.active{{display:grid}}
.card{{background:var(--card);border-radius:var(--r);padding:18px 22px;box-shadow:0 1px 4px rgba(0,0,0,.08);margin-bottom:var(--gap)}}
.card h3{{font-size:14px;font-weight:600;margin-bottom:14px}}
.chart-wrap{{position:relative;height:260px}}
table.sensitivity{{width:100%;border-collapse:collapse;font-size:13px}}
table.sensitivity th{{text-align:left;color:var(--muted);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.5px;padding-bottom:8px;border-bottom:1px solid #e2e6ea}}
table.sensitivity td{{padding:9px 0;border-bottom:1px solid #f0f2f5}}
table.sensitivity th:last-child,table.sensitivity td:last-child{{text-align:right}}
table.sensitivity td:last-child{{font-weight:700}}
table.plans th,table.plans td{{text-align:right;padding-left:12px;white-space:nowrap}}
table.plans th:first-child,table.plans td:first-child{{text-align:left;padding-left:0}}
table.plans td{{font-weight:400}}
table.plans tr.total td{{font-weight:700;border-top:1px solid #e2e6ea}}
.table-scroll{{overflow-x:auto}}
.impact-pos{{color:#16794f}}
.impact-neg{{color:#c0392b}}
.muted{{color:var(--muted);font-weight:400 !important}}
footer{{text-align:center;font-size:11px;color:var(--muted);padding:10px 0}}
@media(max-width:500px){{.kpi-row{{grid-template-columns:1fr}}table.plans{{font-size:12px}}table.plans .opt{{display:none}}table.plans th{{white-space:normal}}table.plans th,table.plans td{{padding-left:8px}}table.plans td .muted{{display:block}}}}
</style>
</head>
<body>
<div class="wrap">
{nav.render_nav_html("energy-report")}
{nav.render_swipe_nav_script("energy-report")}
<header>
  <h1>Rocky Mountain Power: Standard vs. Time-of-Use</h1>
  <span class="meta">Data as of {data_as_of_str} &nbsp;·&nbsp; <a href="." style="color:rgba(255,255,255,.6)">&#8635; refresh</a></span>
</header>

<div class="health-banner" style="display:{health_banner_display}">
  <div class="health-banner-message">{health_banner_message}</div>
  <pre class="health-banner-fix">{RMP_RESET_INSTRUCTIONS}</pre>
</div>

<div class="banner">
  <span class="tier">{_maturity_label(ctx.maturity_tier)}</span> &nbsp;·&nbsp;
  {ctx.day_count} day(s) of data ({date_range_str}) &nbsp;·&nbsp;
  {ctx.hour_coverage_pct:.0f}% hour coverage &nbsp;·&nbsp;
  season(s) observed: {seasons_str} &nbsp;·&nbsp;
  tariff effective {ctx.tariff_effective_date.isoformat()}
</div>

<div class="tabs">
  <button class="tab active" onclick="setTab('cost','cumulative',this)">Cumulative</button>
  <button class="tab" onclick="setTab('cost','month',this)">Latest month</button>
</div>

{cumulative_kpi_html}
{month_kpi_html}

<div class="tabs">
  <button class="tab active" onclick="setTab('projection','observed',this)">Observed</button>
  <button class="tab" onclick="setTab('projection','monthly',this)">Monthly projection</button>
  <button class="tab" onclick="setTab('projection','annual',this)">Annual projection</button>
</div>

<div class="card">
  <div id="tab-projection-observed" class="tabpanel active" data-scope="projection">
    <p>Exact cost for the {ctx.day_count} day(s) of data actually collected, zero scaling.
    This is the only number that's unconditionally honest at any data volume.</p>
  </div>
  <div id="tab-projection-monthly" class="tabpanel" data-scope="projection">
    {"<p>Standard: " + _fmt_money(summer_monthly[0]) + " &nbsp;·&nbsp; TOU: " + _fmt_money(summer_monthly[1]) + " <span class='muted'>(summer rates, scaled from " + str(ctx.day_count) + " observed day(s) -- early projection)</span></p>" if summer_monthly else "<p class='muted'>" + (winter_projection_note or "Not enough data yet for a monthly projection.") + "</p>"}
  </div>
  <div id="tab-projection-annual" class="tabpanel" data-scope="projection">
    {"<p>Standard: " + _fmt_money(summer_annual[0]) + " &nbsp;·&nbsp; TOU: " + _fmt_money(summer_annual[1]) + " <span class='muted'>(summer-only projection -- winter months not yet represented)</span></p>" if summer_annual else "<p class='muted'>" + (winter_projection_note or "Not enough data yet for an annual projection.") + "</p>"}
    {"<p class='muted'>" + winter_projection_note + "</p>" if summer_annual and winter_projection_note else ""}
  </div>
</div>

<div class="card">
  <h3>Month by month: standard vs. TOU</h3>
  {plan_months_html}
</div>

<div class="card">
  <h3>Sensitivity: what would each change be worth?</h3>
  {sensitivity_html}
  <p class="muted" style="margin-top:10px;font-size:12px">Each row is independent -- computed holding everything else at its actually-observed value, not additive. Each is a saving within TOU (TOU as used vs. TOU with the change), not against the standard plan: see the month-by-month table for that. Best-case/upper-bound estimates, not promises.</p>
</div>

<div class="card">
  <h3>Usage breakdown (A/C · EV charging · other/baseline)</h3>
  <div class="chart-wrap"><canvas id="disaggChart"></canvas></div>
</div>

<div class="card">
  <h3>On-peak vs. off-peak usage</h3>
  <div class="chart-wrap"><canvas id="peakChart"></canvas></div>
</div>

<div class="card">
  <h3>Outdoor temperature vs. usage</h3>
  <div class="chart-wrap"><canvas id="tempChart"></canvas></div>
  <p class="muted" style="margin-top:10px;font-size:12px">The two temperature lines aren't measuring the same thing: the north-side sensor runs warm from radiant heat off a nearby concrete patio, while the south-side/carport reading only exists while a Tesla is actually parked there (no direct sun -- a good ambient proxy) and is a plain daily average, not duration-weighted.</p>
</div>

<footer>
  {ctx.guarantee_note}<br>
  Billing-month tiering approximated with calendar-month boundaries (RMP's own cycle runs roughly the 22nd to the 20th).
  RMP's rates changed on 2026-08-10; August's standard-plan cost splits at that date, with the 400 kWh block shared by days on each side (an assumption, not checked against the bill).
  A/C draw is a nameplate-derived estimate (~5.8 kW), not measured.
  Generated {ctx.generated_at.strftime('%Y-%m-%d %H:%M %Z')}.
</footer>
</div>
<script>
const SERIES = {json.dumps(series)};

// Two independent toggle groups live on this page now (cost window, and
// observed/projection) -- `scope` keeps one group's click from clearing
// the other's active tab/panel, since querySelectorAll('.tab') alone
// would match both groups' buttons.
function setTab(scope, name, btn) {{
  btn.closest('.tabs').querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.tabpanel[data-scope="' + scope + '"]').forEach(p => p.classList.remove('active'));
  document.getElementById('tab-' + scope + '-' + name).classList.add('active');
}}

// Chart.js can't consume CSS custom properties directly (canvas, not DOM
// styling), so grid/tick colors -- unlike the page chrome, which is pure
// CSS -- are computed here and re-applied on 'themechange'. Series/dataset
// colors (the hex literals in each new Chart(...) call below) stay fixed
// across themes on purpose, same as cigar_dashboard's per-device colors.
function isDarkMode() {{
  const dt = document.documentElement.getAttribute('data-theme');
  if (dt === 'dark') return true;
  if (dt === 'light') return false;
  return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
}}

function chartThemeColors() {{
  const dark = isDarkMode();
  const muted = getComputedStyle(document.documentElement).getPropertyValue('--muted').trim();
  return {{
    grid: dark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.04)',
    tick: muted || (dark ? '#8b93a7' : '#6c757d'),
  }};
}}

let themeColors = chartThemeColors();

const commonOpts = {{
  responsive: true, maintainAspectRatio: false, animation: false,
  interaction: {{mode: 'index', intersect: false}},
  plugins: {{
    tooltip: {{callbacks: {{label: ctx => `${{ctx.dataset.label}}: ${{ctx.parsed.y}} kWh`}}}}
  }},
  scales: {{
    x: {{stacked: true, grid: {{display: false}}, ticks: {{font: {{size: 10}}, color: themeColors.tick}}}},
    y: {{stacked: true, beginAtZero: true, grid: {{color: themeColors.grid}}, ticks: {{font: {{size: 10}}, color: themeColors.tick, callback: v => v + ' kWh'}}}}
  }}
}};

const disaggOpts = {{
  ...commonOpts,
  plugins: {{
    ...commonOpts.plugins,
    tooltip: {{
      callbacks: {{
        label: ctx => `${{ctx.dataset.label}}: ${{ctx.parsed.y}} kWh`,
        footer: items => `Total: ${{items.reduce((sum, item) => sum + item.parsed.y, 0).toFixed(2)}} kWh`
      }}
    }}
  }}
}};

const disaggChart = new Chart(document.getElementById('disaggChart'), {{
  type: 'bar',
  data: {{
    labels: SERIES.labels,
    datasets: [
      {{label: 'A/C (estimated)', data: SERIES.ac, backgroundColor: '#d97706'}},
      {{label: 'EV charging', data: SERIES.ev, backgroundColor: '#7c3aed'}},
      {{label: 'Other/baseline', data: SERIES.other, backgroundColor: '#94a3b8'}},
    ]
  }},
  options: disaggOpts
}});

const peakChart = new Chart(document.getElementById('peakChart'), {{
  type: 'bar',
  data: {{
    labels: SERIES.labels,
    datasets: [
      {{label: 'On-peak (6-10pm weekdays)', data: SERIES.onpeak, backgroundColor: '#c0392b'}},
      {{label: 'Off-peak', data: SERIES.offpeak, backgroundColor: '#4da3ff'}},
    ]
  }},
  options: commonOpts
}});

const tempOpts = {{
  ...commonOpts,
  plugins: {{
    ...commonOpts.plugins,
    tooltip: {{
      callbacks: {{
        label: ctx => {{
          if (ctx.dataset.yAxisID === 'y1') {{
            return `${{ctx.dataset.label}}: ${{ctx.parsed.y}}°F`;
          }}
          const aside = ctx.dataset.label === 'A/C (estimated)'
            ? ` (~${{SERIES.ac_hours[ctx.dataIndex]}} hrs)`
            : '';
          return `${{ctx.dataset.label}}: ${{ctx.parsed.y}} kWh${{aside}}`;
        }}
      }}
    }}
  }},
  scales: {{
    x: {{grid: {{display: false}}, ticks: {{font: {{size: 10}}, color: themeColors.tick}}}},
    y: {{beginAtZero: true, grid: {{color: themeColors.grid}}, ticks: {{font: {{size: 10}}, color: themeColors.tick, callback: v => v + ' kWh'}}}},
    y1: {{position: 'right', grid: {{display: false}}, ticks: {{font: {{size: 10}}, color: themeColors.tick, callback: v => v + '°F'}}}}
  }}
}};

const tempChart = new Chart(document.getElementById('tempChart'), {{
  type: 'bar',
  data: {{
    labels: SERIES.labels,
    datasets: [
      {{type: 'bar', label: 'Total usage', data: SERIES.total, backgroundColor: '#94a3b8', yAxisID: 'y'}},
      {{type: 'bar', label: 'A/C (estimated)', data: SERIES.ac, backgroundColor: '#d97706', yAxisID: 'y'}},
      {{type: 'line', label: 'Outdoor temp (avg)', data: SERIES.temp_f, borderColor: '#4da3ff', backgroundColor: '#4da3ff', yAxisID: 'y1', spanGaps: false, tension: 0.3}},
      {{type: 'line', label: 'South side / carport (avg)', data: SERIES.temp_f_south, borderColor: '#16794f', backgroundColor: '#16794f', yAxisID: 'y1', spanGaps: false, tension: 0.3}},
    ]
  }},
  options: tempOpts
}});

// Re-applied on every 'themechange' (the OS scheme changing while the page
// is open, per site_shared.theme's watch script -- the only way this
// event ever fires now, since there's no toggle anymore) -- Chart.js
// draws to canvas, so it never picks up new CSS custom property values
// on its own the way the rest of the page's
// pure-CSS chrome does.
function applyChartTheme() {{
  themeColors = chartThemeColors();
  [disaggChart, peakChart, tempChart].forEach(chart => {{
    Object.values(chart.options.scales).forEach(scale => {{
      if (scale.grid) scale.grid.color = themeColors.grid;
      if (scale.ticks) scale.ticks.color = themeColors.tick;
    }});
    chart.update();
  }});
}}
document.addEventListener('themechange', applyChartTheme);
</script>
</body>
</html>"""
