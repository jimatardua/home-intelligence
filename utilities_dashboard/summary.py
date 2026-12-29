"""Builds the Utilities page's per-utility summaries from HA's recorder.

Each utility runs on its own clock, and every summary is honest about it:

- Electricity (Rocky Mountain Power) posts hourly usage once a day, 1-2 days
  late, and routinely drops 1-6 hours of a day (133 of 152 archived days on
  2026-12-11). Days are shown as "N of 24 h reported" when short.
- Water (SLC, Sensus) arrives hours late in ~4-hour steps. Its daily totals
  come from the billing-cycle register (`billing_usage`) read as a meter
  register, because `daily_usage` drops readings posted after midnight and
  `billing_usage`'s HA `sum` drops at every cycle reset (see
  energy_report/ha_recorder.py, MODE_REGISTER).
- Gas (Itron ERT on mrteeny) is near-live, every 15 s to 2.5 min.

All text shown on the page is built here, once, and shipped in data.json;
the page's script only places it (same convention as cigar_dashboard's
banner).
"""

from __future__ import annotations

import calendar
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from energy_report.archive_loader import LOCAL_TZ, HourlyReading
from energy_report.bill_charges import NoBillChargesError, bill_charges_for_date
from energy_report.billing import compute_schedule1_cost
from energy_report.ha_recorder import (
    MODE_REGISTER,
    MODE_SUM,
    DailyUsage,
    get_daily_usage,
    get_latest_state,
    get_latest_statistic_time,
    get_numeric_change,
    get_statistic_hourly_amounts,
)
from energy_report.missing_hours import estimate_missing_hours
from energy_report.tariffs import NoTariffVersionError, tariff_for_date
from site_shared.values import float_or_none
from utilities_dashboard.gas_tariff import NoGasTariffError, estimate_gas_cost
from utilities_dashboard.slc_tariff import NoSlcChargesError, in_sewer_basis_period, slc_charges_for_date

ELECTRICITY_STATISTIC = "rocky_mountain_power:energy_consumption"
ELECTRICITY_SYNC_PROBLEM = "binary_sensor.rocky_mountain_power_sync_problem"
ELECTRICITY_SYNC_STATUS = "sensor.rocky_mountain_power_sync_status"

WATER_STATISTIC = "sensor.sensus_analytics_billing_usage"
WATER_LAST_READ = "sensor.sensus_analytics_last_read"
WATER_CYCLE_USAGE = "sensor.sensus_analytics_billing_usage"
WATER_CYCLE_COST = "sensor.sensus_analytics_billing_cost"

GAS_STATISTIC = "sensor.gas_meter_total"
GAS_COLLECTOR_PROBLEM = "binary_sensor.gas_collector_problem"
GAS_COLLECTOR_STATUS = "sensor.gas_collector_status"

TREND_DAYS = 30
FT3_PER_CCF = 100
GAS_FLOW_WINDOW = timedelta(minutes=15)

# An electricity day counts as posted once RMP has reported this many hours
# of it: RMP drops a few hours of most days for good, so waiting for 24
# would mean never showing a "latest day" at all.
ELECTRICITY_POSTED_MIN_HOURS = 20.0

# (aging after, stale after) for each utility's "as of" time. Electricity is
# normally 1-2 days behind; water up to ~8 hours; gas every few minutes.
FRESHNESS_LIMITS: dict[str, tuple[timedelta, timedelta]] = {
    "electricity": (timedelta(hours=48), timedelta(hours=72)),
    "water": (timedelta(hours=8), timedelta(hours=24)),
    "gas": (timedelta(minutes=20), timedelta(minutes=60)),
}

LEVEL_OK = "ok"
LEVEL_AGING = "aging"
LEVEL_STALE = "stale"
LEVEL_NO_DATA = "no-data"


@dataclass(frozen=True)
class Line:
    label: str
    value: str
    note: str | None = None


@dataclass(frozen=True)
class Bar:
    day: date
    amount: float | None
    partial: bool


@dataclass(frozen=True)
class UtilitySummary:
    key: str
    label: str
    unit: str
    level: str  # LEVEL_*
    as_of_text: str
    problem: str | None
    headline: Line
    lines: list[Line] = field(default_factory=list)
    month: list[Line] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    bars: list[Bar] = field(default_factory=list)


# --- formatting --------------------------------------------------------------

def _fmt_amount(value: float | None, unit: str) -> str:
    if value is None:
        return "--"
    decimals = 1 if unit == "kWh" else 2
    return f"{value:,.{decimals}f} {unit}"


def _fmt_dollars(value: float | None) -> str:
    return "--" if value is None else f"${value:,.2f}"


def _fmt_day(d: date) -> str:
    return f"{d:%a} {d:%b} {d.day}"


def _fmt_time(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).strftime("%-I:%M %p").lower()


def _fmt_as_of(as_of: datetime | None, now: datetime) -> str:
    if as_of is None:
        return "no data yet"
    local = as_of.astimezone(LOCAL_TZ)
    if (local.hour, local.minute) == (0, 0):
        # The end of a whole posted day (electricity): name the day itself.
        return f"through {_fmt_day(local.date() - timedelta(days=1))}"
    if local.date() == now.date():
        return f"as of {_fmt_time(local)}"
    if local.date() == now.date() - timedelta(days=1):
        return f"as of yesterday {_fmt_time(local)}"
    return f"as of {local:%b} {local.day}, {_fmt_time(local)}"


def _span_text(first: date, last: date) -> str:
    if first == last:
        return f"{first:%b} {first.day}"
    return f"{first:%b} {first.day}–{last.day}"


def freshness_level(key: str, as_of: datetime | None, now: datetime) -> str:
    if as_of is None:
        return LEVEL_NO_DATA
    aging, stale = FRESHNESS_LIMITS[key]
    age = now - as_of
    if age > stale:
        return LEVEL_STALE
    if age > aging:
        return LEVEL_AGING
    return LEVEL_OK


# --- month-to-date comparison -------------------------------------------------

def _previous_month_span(first: date, last: date) -> tuple[date, date] | None:
    """The same days of the previous month as first..last, clipped to that
    month's length (Mar 1-31 compares with Feb 1-28). None if empty."""
    prev_last_of_month = first.replace(day=1) - timedelta(days=1)
    prev_first = prev_last_of_month.replace(day=1)
    if first.day > prev_last_of_month.day:
        return None
    return prev_first, prev_first.replace(day=min(last.day, prev_last_of_month.day))


def _total(days: list[DailyUsage], first: date, last: date) -> tuple[float | None, bool]:
    """Sum of amounts in first..last, and whether every day in it had data."""
    in_span = [d for d in days if first <= d.day <= last]
    amounts = [d.amount for d in in_span if d.amount is not None]
    every_day = bool(in_span) and len(amounts) == len(in_span) and len(in_span) == (last - first).days + 1
    return (sum(amounts) if amounts else None), every_day


def _comparison_line(days: list[DailyUsage], first: date, last: date, unit: str) -> Line | None:
    previous = _previous_month_span(first, last)
    if previous is None:
        return None
    prev_first, prev_last = previous
    prev_total, prev_complete = _total(days, prev_first, prev_last)
    label = f"vs {_span_text(prev_first, prev_last)}"
    if prev_total is None or not prev_complete:
        return Line(label, "no comparison", note="history doesn't cover those days")
    this_total, _ = _total(days, first, last)
    if this_total is None or prev_total <= 0:
        return Line(label, _fmt_amount(prev_total, unit))
    change = (this_total - prev_total) / prev_total * 100
    arrow = "▲" if change > 0 else ("▼" if change < 0 else "=")
    return Line(label, f"{arrow} {abs(change):.0f}%", note=_fmt_amount(prev_total, unit))


def _month_lines(
    days: list[DailyUsage], last_full_day: date | None, today: date, unit: str,
    cost: float | None, cost_label: str, usage_note: str | None = None,
) -> list[Line]:
    """Usage (and cost) for this month's full days, plus the comparison."""
    month_first = today.replace(day=1)
    if last_full_day is None or last_full_day < month_first:
        return [Line(f"{today:%B}", "no full days yet")]
    total, _ = _total(days, month_first, last_full_day)
    if total is None:
        return [Line(f"{today:%B}", "no data yet")]
    lines = [Line(_span_text(month_first, last_full_day), _fmt_amount(total, unit), note=usage_note)]
    if cost is not None:
        lines.append(Line(cost_label, _fmt_dollars(cost)))
    comparison = _comparison_line(days, month_first, last_full_day, unit)
    if comparison is not None:
        lines.append(comparison)
    return lines


def _is_posted(d: DailyUsage, min_hours: float | None) -> bool:
    """Whether a day's data is in: all of its hours, or, where a source
    never reports every hour (electricity), at least `min_hours` of them."""
    if d.amount is None:
        return False
    needed = d.expected_hours if min_hours is None else min(min_hours, d.expected_hours)
    return d.covered_hours >= needed - 1e-6


def _bars(days: list[DailyUsage], today: date, min_hours: float | None = None) -> list[Bar]:
    """The last TREND_DAYS days; a day whose data isn't all in yet (today,
    or a day RMP is still posting) is marked partial."""
    first = today - timedelta(days=TREND_DAYS - 1)
    return [
        Bar(day=d.day, amount=d.amount, partial=d.amount is not None and not _is_posted(d, min_hours))
        for d in days
        if d.day >= first
    ]


def _window_days(conn: sqlite3.Connection, statistic_id: str, now: datetime, mode: str) -> list[DailyUsage]:
    today = now.date()
    first = min(today - timedelta(days=TREND_DAYS - 1), (today.replace(day=1) - timedelta(days=1)).replace(day=1))
    return get_daily_usage(conn, statistic_id, first, today, now, mode)


def _is_on(conn: sqlite3.Connection, entity_id: str) -> bool:
    return (get_latest_state(conn, entity_id) or "").lower() == "on"


# --- electricity ----------------------------------------------------------------

def _midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=LOCAL_TZ)


def _electricity_hours(
    conn: sqlite3.Connection, first: date, last: date
) -> tuple[list[tuple[datetime, float]], list[tuple[datetime, float]]]:
    """(reported hours, estimates for the hours RMP left out) in first..last."""
    start, end = _midnight(first), _midnight(last + timedelta(days=1))
    # A day either side, for the neighbors of gaps at the window's edges.
    nearby = get_statistic_hourly_amounts(
        conn, ELECTRICITY_STATISTIC, _midnight(first - timedelta(days=1)), _midnight(last + timedelta(days=2)), MODE_SUM
    )
    reported = [(at, kwh) for at, kwh in nearby if start <= at < end]
    return reported, estimate_missing_hours(nearby, start, end)


def _add_estimates(days: list[DailyUsage], estimates: list[tuple[datetime, float]]) -> list[DailyUsage]:
    """`days` with each day's estimated hours added to its reported usage."""
    extra: dict[date, float] = {}
    for at, kwh in estimates:
        extra[at.date()] = extra.get(at.date(), 0.0) + kwh
    return [
        replace(d, amount=d.amount + extra[d.day]) if d.amount is not None and d.day in extra else d for d in days
    ]


def _electricity_cost(hours: list[tuple[datetime, float]], first: date, last: date) -> float | None:
    """Schedule 1 standard-plan estimate for first..last: energy for
    `hours` plus the customer charge prorated by days, with RMP's
    surcharges and taxes."""""
    if not hours:
        return None
    # compute_schedule1_cost only reads start_local and usage_kwh; the
    # archive-provenance fields don't apply to statistics rows.
    readings = [HourlyReading(start_local=t, usage_kwh=kwh, source_date=t.date(), fetched_at=t) for t, kwh in hours]
    try:
        [monthly] = compute_schedule1_cost(readings)
        tariff = tariff_for_date(first)
        charges = bill_charges_for_date(first)
    except (NoTariffVersionError, NoBillChargesError, ValueError):
        return None
    days_in_month = calendar.monthrange(first.year, first.month)[1]
    days = (last - first).days + 1
    return charges.total_dollars(monthly.energy_cost_dollars, tariff.customer_charge_dollars * days / days_in_month)


def electricity_summary(conn: sqlite3.Connection, now: datetime) -> UtilitySummary:
    unit = "kWh"
    today = now.date()
    days = _window_days(conn, ELECTRICITY_STATISTIC, now, MODE_SUM)
    as_of = get_latest_statistic_time(conn, ELECTRICITY_STATISTIC)

    posted = [d for d in days if d.day < today and _is_posted(d, ELECTRICITY_POSTED_MIN_HOURS)]
    latest = posted[-1] if posted else None
    if latest is None:
        headline = Line("Latest posted day", "--", note="nothing posted in the last month")
    else:
        note = None
        if latest.covered_hours < latest.expected_hours - 1e-6:
            note = f"{latest.covered_hours:.0f} of {latest.expected_hours:.0f} h reported"
        headline = Line(f"Latest posted day · {_fmt_day(latest.day)}", _fmt_amount(latest.amount, unit), note=note)

    last_full_day = latest.day if latest else None
    month_first = today.replace(day=1)
    cost, usage_note, month_days = None, None, days
    if last_full_day is not None and last_full_day >= month_first:
        reported, estimates = _electricity_hours(conn, month_first, last_full_day)
        cost = _electricity_cost(reported + estimates, month_first, last_full_day)
        month_days = _add_estimates(days, estimates)
        if estimates:
            usage_note = f"incl. {_fmt_amount(sum(kwh for _, kwh in estimates), unit)} estimated"
        # Last month's days get the same treatment, so the comparison is fair.
        previous = _previous_month_span(month_first, last_full_day)
        if previous is not None:
            month_days = _add_estimates(month_days, _electricity_hours(conn, *previous)[1])

    problem = None
    if _is_on(conn, ELECTRICITY_SYNC_PROBLEM):
        status = get_latest_state(conn, ELECTRICITY_SYNC_STATUS) or "unknown"
        problem = f"Rocky Mountain Power sync problem (status: {status})."

    return UtilitySummary(
        key="electricity",
        label="Electricity",
        unit=unit,
        level=freshness_level("electricity", as_of, now),
        as_of_text=_fmt_as_of(as_of, now),
        problem=problem,
        headline=headline,
        month=_month_lines(month_days, last_full_day, today, unit, cost, "Cost est. (incl. tax)", usage_note),
        notes=[
            "Rocky Mountain Power posts usage once a day, 1–2 days late, and never reports some hours. "
            "The month's figures estimate those; the daily bars don't.",
            "Cost: Schedule 1 standard plan with surcharges and taxes, customer charge prorated.",
        ],
        bars=_bars(days, today, ELECTRICITY_POSTED_MIN_HOURS),
    )


# --- water ------------------------------------------------------------------------

def _parse_time(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def water_summary(conn: sqlite3.Connection, now: datetime) -> UtilitySummary:
    unit = "CCF"
    today = now.date()
    yesterday = today - timedelta(days=1)
    days = _window_days(conn, WATER_STATISTIC, now, MODE_REGISTER)
    as_of = _parse_time(get_latest_state(conn, WATER_LAST_READ))
    by_day = {d.day: d for d in days}

    y = by_day.get(yesterday)
    headline = Line(f"Yesterday · {_fmt_day(yesterday)}", _fmt_amount(y.amount if y else None, unit))

    lines = []
    t = by_day.get(today)
    as_of_note = f"read {_fmt_time(as_of)}" if as_of and as_of.astimezone(LOCAL_TZ).date() == today else None
    lines.append(Line("Today so far", _fmt_amount(t.amount if t else None, unit), note=as_of_note))

    cycle_usage = float_or_none(get_latest_state(conn, WATER_CYCLE_USAGE))
    cycle_water = float_or_none(get_latest_state(conn, WATER_CYCLE_COST))
    lines.append(Line("This billing cycle", _fmt_amount(cycle_usage, unit)))
    notes = ["SLC posts meter reads a few hours late, in steps."]
    try:
        charges = slc_charges_for_date(today)
    except NoSlcChargesError:
        charges = None
    lines.append(Line("Water", _fmt_dollars(cycle_water), note="cycle to date"))
    if charges is not None:
        lines.append(Line("Sewer", _fmt_dollars(charges.sewer_per_cycle), note="fixed per cycle"))
        if cycle_water is not None:
            lines.append(Line("SLC bill so far, est.", _fmt_dollars(charges.bill_total(cycle_water)),
                              note="+ garbage, storm water, street lights, franchise"))
        if in_sewer_basis_period(today):
            notes.append(
                f"Dec–Feb water use sets sewer charges from next July (now {charges.sewer_flow_units:g} "
                f"units × ${charges.sewer_flow_rate_per_unit:.2f})."
            )

    return UtilitySummary(
        key="water",
        label="Water & sewer",
        unit=unit,
        level=freshness_level("water", as_of, now),
        as_of_text=_fmt_as_of(as_of, now),
        problem=None,
        headline=headline,
        lines=lines,
        month=_month_lines(days, yesterday, today, unit, None, ""),
        notes=notes,
        bars=_bars(days, today),
    )


# --- gas --------------------------------------------------------------------------

def _gas_flow_ft3_per_hour(conn: sqlite3.Connection, now: datetime) -> float | None:
    """Average flow over the last GAS_FLOW_WINDOW, from the raw readings."""
    change_ccf = get_numeric_change(conn, GAS_STATISTIC, now - GAS_FLOW_WINDOW, now)
    if change_ccf is None:
        return None
    return change_ccf * FT3_PER_CCF * (timedelta(hours=1) / GAS_FLOW_WINDOW)


def _gas_flow_text(conn: sqlite3.Connection, now: datetime) -> str:
    per_hour = _gas_flow_ft3_per_hour(conn, now)
    return "--" if per_hour is None else f"{per_hour:,.0f} ft³/h"


def _gas_problem(conn: sqlite3.Connection) -> str | None:
    if not _is_on(conn, GAS_COLLECTOR_PROBLEM):
        return None
    status = get_latest_state(conn, GAS_COLLECTOR_STATUS) or "unknown"
    return f"Gas collector on mrteeny reports a problem (status: {status})."


@dataclass(frozen=True)
class GasNow:
    """Gas use right now, for a compact tile (home_dashboard)."""

    today_ccf: float | None
    today_partial: bool  # the data starts partway through today
    today_dollars: float | None  # usage charge with taxes, no prorated fee
    flow_ft3_per_hour: float | None
    level: str
    problem: str | None


def gas_now(conn: sqlite3.Connection, now: datetime) -> GasNow:
    today = now.date()
    [t] = get_daily_usage(conn, GAS_STATISTIC, today, today, now, mode=MODE_SUM)
    dollars = None
    if t.amount is not None:
        try:
            dollars = estimate_gas_cost(t.amount, today, 0).usage_dollars
        except NoGasTariffError:
            dollars = None
    return GasNow(
        today_ccf=t.amount,
        today_partial=t.amount is not None and not t.complete,
        today_dollars=dollars,
        flow_ft3_per_hour=_gas_flow_ft3_per_hour(conn, now),
        level=freshness_level("gas", get_latest_statistic_time(conn, GAS_STATISTIC), now),
        problem=_gas_problem(conn),
    )


def gas_summary(conn: sqlite3.Connection, now: datetime) -> UtilitySummary:
    unit = "CCF"
    today = now.date()
    yesterday = today - timedelta(days=1)
    days = _window_days(conn, GAS_STATISTIC, now, MODE_SUM)
    as_of = get_latest_statistic_time(conn, GAS_STATISTIC)
    by_day = {d.day: d for d in days}

    y = by_day.get(yesterday)
    t = by_day.get(today)
    today_note = None if t is None or t.complete else "data starts partway through today"
    today_line = Line("Today so far", _fmt_amount(t.amount if t else None, unit), note=today_note)
    lines = [Line("Flowing now", _gas_flow_text(conn, now), note="last 15 min")]
    if y is not None and y.amount is not None:
        headline = Line(f"Yesterday · {_fmt_day(yesterday)}", _fmt_amount(y.amount, unit))
        lines.append(today_line)
    else:
        # No full day yet (the collector's first day): lead with today.
        headline = today_line

    month_first = today.replace(day=1)
    cost = None
    total, _ = _total(days, month_first, yesterday) if yesterday >= month_first else (None, False)
    if total is not None:
        covered_days = sum(d.covered_hours for d in days if month_first <= d.day <= yesterday) / 24
        try:
            cost = estimate_gas_cost(total, month_first, covered_days).total_dollars
        except NoGasTariffError:
            cost = None

    return UtilitySummary(
        key="gas",
        label="Gas",
        unit=unit,
        level=freshness_level("gas", as_of, now),
        as_of_text=_fmt_as_of(as_of, now),
        problem=_gas_problem(conn),
        headline=headline,
        lines=lines,
        month=_month_lines(days, yesterday, today, unit, cost, "Cost est. (incl. tax)"),
        notes=["Read from the meter's radio every 15 s to 2.5 min; matches Enbridge's billing register.",
               "Cost: Enbridge rate GS from the 12/09/2026 bill, fee prorated, taxes included."],
        bars=_bars(days, today),
    )


def build_summaries(conn: sqlite3.Connection, now: datetime) -> list[UtilitySummary]:
    return [electricity_summary(conn, now), water_summary(conn, now), gas_summary(conn, now)]
