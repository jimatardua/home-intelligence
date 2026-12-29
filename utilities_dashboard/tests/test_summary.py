from __future__ import annotations

from datetime import date, timedelta

import pytest

from utilities_dashboard.summary import (
    Line,
    ELECTRICITY_STATISTIC,
    ELECTRICITY_SYNC_PROBLEM,
    ELECTRICITY_SYNC_STATUS,
    GAS_COLLECTOR_PROBLEM,
    GAS_COLLECTOR_STATUS,
    GAS_STATISTIC,
    LEVEL_AGING,
    LEVEL_NO_DATA,
    LEVEL_OK,
    LEVEL_STALE,
    TREND_DAYS,
    WATER_CYCLE_COST,
    WATER_CYCLE_USAGE,
    WATER_LAST_READ,
    WATER_STATISTIC,
    _previous_month_span,
    build_summaries,
    electricity_summary,
    freshness_level,
    gas_now,
    gas_summary,
    water_summary,
)
from utilities_dashboard.tests.conftest import local

NOW = local(2026, 12, 11, 9, 30)


def _values(lines):
    return {line.label: line.value for line in lines}


# --- freshness -------------------------------------------------------------------

@pytest.mark.parametrize(
    "age, expected",
    [(timedelta(minutes=5), LEVEL_OK), (timedelta(minutes=30), LEVEL_AGING), (timedelta(hours=2), LEVEL_STALE)],
)
def test_gas_freshness_levels(age, expected):
    assert freshness_level("gas", NOW - age, NOW) == expected


def test_no_as_of_is_no_data():
    assert freshness_level("water", None, NOW) == LEVEL_NO_DATA


def test_electricity_two_days_behind_is_only_aging():
    assert freshness_level("electricity", NOW - timedelta(hours=50), NOW) == LEVEL_AGING


# --- previous-month span --------------------------------------------------------

def test_previous_month_span_clips_to_the_shorter_month():
    assert _previous_month_span(date(2026, 3, 1), date(2026, 3, 31)) == (date(2026, 2, 1), date(2026, 2, 28))


def test_previous_month_span_same_days():
    assert _previous_month_span(date(2026, 12, 1), date(2026, 12, 9)) == (date(2026, 11, 1), date(2026, 11, 9))


# --- electricity ----------------------------------------------------------------

def _electricity_days(recorder, first: date, last: date, kwh_per_hour: float, skip_hours=()):
    """Hourly RMP rows for whole days, leaving out `skip_hours` (local hour
    numbers) on every day, like RMP's unreported hours."""
    total = 1000.0
    recorder.hourly_at(ELECTRICITY_STATISTIC, local(first.year, first.month, first.day) - timedelta(hours=1), 0.5, total)
    d = first
    while d <= last:
        for h in range(24):
            if h in skip_hours:
                continue
            total += kwh_per_hour
            recorder.hourly_at(ELECTRICITY_STATISTIC, local(d.year, d.month, d.day, h), kwh_per_hour, total)
        d += timedelta(days=1)


def test_electricity_headline_is_the_latest_posted_day_with_unreported_hours_noted(recorder):
    _electricity_days(recorder, date(2026, 11, 1), date(2026, 12, 8), 1.0, skip_hours=(16, 17))
    # Dec 9 only partly posted (10 hours): not yet the headline.
    for h in range(10):
        recorder.hourly_at(ELECTRICITY_STATISTIC, local(2026, 12, 9, h), 1.0, 2000.0 + h)

    s = electricity_summary(recorder.conn, NOW)

    assert s.headline.label == "Latest posted day · Tue Dec 8"
    assert s.headline.value == "22.0 kWh"
    assert s.headline.note == "22 of 24 h reported"
    month = _values(s.month)
    # The month adds an estimate for the 2 missing hours a day; the headline doesn't.
    assert month["Dec 1–8"] == "192.0 kWh"
    assert s.month[0].note == "incl. 16.0 kWh estimated"
    # 192 vs 193 kWh: Nov 1, when the clocks went back, had 25 hours.
    assert month["vs Nov 1–8"] == "▼ 1%"
    assert month["Cost est. (incl. tax)"].startswith("$")


def test_electricity_cost_includes_prorated_customer_charge_surcharges_and_tax(recorder):
    _electricity_days(recorder, date(2026, 12, 1), date(2026, 12, 10), 1.0)

    s = electricity_summary(recorder.conn, NOW)

    # 240 kWh in winter tier 1 at 8.7020¢ + $12 × 10/31, then the bill's
    # surcharges (energy_report/bill_charges.py) and 11.6% tax.
    energy, customer = 240 * 0.087020, 12 * 10 / 31
    expected = (customer + energy * 1.071 * 1.0384 + (energy + customer) * 0.0195) * 1.116
    assert _values(s.month)["Cost est. (incl. tax)"] == f"${expected:,.2f}"


def test_missing_hours_cost_the_same_as_reported_ones(recorder):
    _electricity_days(recorder, date(2026, 12, 1), date(2026, 12, 10), 1.0, skip_hours=(16, 17))

    s = electricity_summary(recorder.conn, NOW)

    energy, customer = 240 * 0.087020, 12 * 10 / 31  # as if all 240 hours were reported
    expected = (customer + energy * 1.071 * 1.0384 + (energy + customer) * 0.0195) * 1.116
    assert _values(s.month)["Cost est. (incl. tax)"] == f"${expected:,.2f}"


def test_no_estimate_note_when_every_hour_is_reported(recorder):
    _electricity_days(recorder, date(2026, 11, 30), date(2026, 12, 10), 1.0)

    assert electricity_summary(recorder.conn, NOW).month[0].note is None


def test_month_comparison_estimates_both_months(recorder):
    # November drops 4 hours a day and December none: use was the same.
    _electricity_days(recorder, date(2026, 11, 1), date(2026, 11, 30), 1.0, skip_hours=(3, 4, 16, 17))
    total = 5000.0
    for h in range(10 * 24):
        total += 1.0
        recorder.hourly_at(ELECTRICITY_STATISTIC, local(2026, 12, 1) + timedelta(hours=h), 1.0, total)

    line = next(l for l in electricity_summary(recorder.conn, NOW).month if l.label.startswith("vs"))
    assert line.note == "241.0 kWh"  # Nov 1 was 25 hours long


def test_bars_show_only_reported_use(recorder):
    _electricity_days(recorder, date(2026, 12, 1), date(2026, 12, 8), 1.0, skip_hours=(16, 17))

    by_day = {b.day: b for b in electricity_summary(recorder.conn, NOW).bars}
    assert by_day[date(2026, 12, 8)].amount == pytest.approx(22.0)


def test_electricity_day_still_posting_is_a_partial_bar(recorder):
    _electricity_days(recorder, date(2026, 12, 1), date(2026, 12, 8), 1.0)
    for h in range(10):
        recorder.hourly_at(ELECTRICITY_STATISTIC, local(2026, 12, 9, h), 1.0, 2000.0 + h)

    by_day = {b.day: b for b in electricity_summary(recorder.conn, NOW).bars}

    assert by_day[date(2026, 12, 9)].partial
    assert not by_day[date(2026, 12, 8)].partial


def test_electricity_as_of_names_the_last_posted_day(recorder):
    _electricity_days(recorder, date(2026, 12, 1), date(2026, 12, 9), 1.0)

    assert electricity_summary(recorder.conn, NOW).as_of_text == "through Wed Dec 9"


def test_electricity_without_data(recorder):
    s = electricity_summary(recorder.conn, NOW)

    assert s.level == LEVEL_NO_DATA
    assert s.headline.value == "--"
    assert _values(s.month) == {"December": "no full days yet"}
    assert len(s.bars) == TREND_DAYS
    assert all(b.amount is None for b in s.bars)


def test_electricity_sync_problem_is_reported(recorder):
    recorder.state(ELECTRICITY_SYNC_PROBLEM, "on", NOW - timedelta(hours=1))
    recorder.state(ELECTRICITY_SYNC_STATUS, "auth_failed", NOW - timedelta(hours=1))

    assert electricity_summary(recorder.conn, NOW).problem == "Rocky Mountain Power sync problem (status: auth_failed)."


def test_bars_cover_thirty_days_with_partial_and_gap_days(recorder):
    _electricity_days(recorder, date(2026, 11, 20), date(2026, 12, 8), 1.0, skip_hours=(3,))

    bars = electricity_summary(recorder.conn, NOW).bars

    assert len(bars) == TREND_DAYS
    assert bars[-1].day == NOW.date()
    by_day = {b.day: b for b in bars}
    assert by_day[date(2026, 12, 8)].amount == pytest.approx(23.0)
    assert not by_day[date(2026, 12, 8)].partial  # 23 h reported: counts as posted
    assert by_day[date(2026, 12, 10)].amount is None  # not posted: a gap


# --- water ------------------------------------------------------------------------

def _water(recorder):
    # Billing register: 13.9 CCF at the end of Dec 8's cycle, reset on Dec 9,
    # then 0.45 on Dec 9, 0.44 on Dec 10, 0.22 so far today.
    recorder.hourly_at(WATER_STATISTIC, local(2026, 11, 30, 23), 10.0, 100.0)
    for day in range(1, 9):
        for h in range(24):
            recorder.hourly_at(WATER_STATISTIC, local(2026, 12, day, h), 10.0 + day * 0.4 - (0.4 if h < 12 else 0), None)
    for h in range(24):
        recorder.hourly_at(WATER_STATISTIC, local(2026, 12, 9, h), 0.0 if h < 8 else 0.45, None)
        recorder.hourly_at(WATER_STATISTIC, local(2026, 12, 10, h), 0.45 if h < 8 else 0.89, None)
    for h in range(9):
        recorder.hourly_at(WATER_STATISTIC, local(2026, 12, 11, h), 0.89 if h < 8 else 1.11, None)
    recorder.state(WATER_LAST_READ, "2026-12-11T14:00:00+00:00", local(2026, 12, 11, 8, 3))
    recorder.state(WATER_CYCLE_USAGE, "1.11", local(2026, 12, 11, 8, 33))
    recorder.state(WATER_CYCLE_COST, "44.82", local(2026, 12, 11, 8, 33))


def test_water_reads_the_register_across_the_cycle_reset(recorder):
    _water(recorder)

    s = water_summary(recorder.conn, NOW)

    assert s.headline.label == "Yesterday · Thu Dec 10"
    assert s.headline.value == "0.44 CCF"
    lines = _values(s.lines)
    assert lines["Today so far"] == "0.22 CCF"
    assert lines["This billing cycle"] == "1.11 CCF"
    assert s.as_of_text == "as of 7:00 am"
    assert s.level == LEVEL_OK
    bars = {b.day: b.amount for b in s.bars}
    assert bars[date(2026, 12, 9)] == pytest.approx(0.45)  # not the 13.9 drop


def test_water_shows_sewer_and_a_whole_bill_estimate(recorder):
    _water(recorder)

    lines = _values(water_summary(recorder.conn, NOW).lines)

    assert lines["Water"] == "$44.82"
    assert lines["Sewer"] == "$88.30"
    # 44.82 + 88.30 + 34.95 + 14.70 + 41.05 + 6% × (44.82 + 88.30 + 14.70)
    assert lines["SLC bill so far, est."] == "$232.69"


def test_water_sewer_basis_note_only_in_december_through_february(recorder):
    _water(recorder)

    december = water_summary(recorder.conn, NOW).notes
    march = water_summary(recorder.conn, local(2027, 3, 2, 9)).notes

    assert any("sets sewer charges from next July" in n for n in december)
    assert not any("sewer" in n for n in march)


def test_water_without_cycle_cost_has_no_bill_estimate(recorder):
    lines = _values(water_summary(recorder.conn, NOW).lines)

    assert lines["Water"] == "--"
    assert "SLC bill so far, est." not in lines


# --- gas --------------------------------------------------------------------------

def _gas_first_day(recorder):
    recorder.short(GAS_STATISTIC, local(2026, 12, 11, 8, 30), [(1793.44, 0.0), (1793.50, 0.06), (1793.62, 0.18)])
    recorder.hourly_at(GAS_STATISTIC, local(2026, 12, 11, 8), 1793.62, 0.18)
    recorder.short(GAS_STATISTIC, local(2026, 12, 11, 9), [(1793.70, 0.26), (1793.80, 0.36)])
    recorder.state(GAS_STATISTIC, "1793.60", local(2026, 12, 11, 9, 10))
    recorder.state(GAS_STATISTIC, "1793.82", local(2026, 12, 11, 9, 28))


def test_gas_on_its_first_day(recorder):
    _gas_first_day(recorder)

    s = gas_summary(recorder.conn, NOW)

    assert s.headline == Line("Today so far", "0.36 CCF", note="data starts partway through today")
    lines = _values(s.lines)
    # 0.22 CCF in the last 15 minutes = 22 ft³ -> 88 ft³/h.
    assert lines == {"Flowing now": "88 ft³/h"}
    assert s.as_of_text == "as of 9:10 am"
    assert s.level == LEVEL_OK
    assert _values(s.month) == {"December": "no data yet"}


def test_gas_month_cost_and_flow_with_history(recorder):
    recorder.hourly_at(GAS_STATISTIC, local(2026, 11, 30, 23), 1700.0, 0.0)
    total = 0.0
    for day in range(1, 12):
        for h in range(24 if day < 11 else 9):
            total += 0.2
            recorder.hourly_at(GAS_STATISTIC, local(2026, 12, day, h), 1700 + total, total)

    s = gas_summary(recorder.conn, NOW)

    assert s.headline.value == "4.80 CCF"
    assert _values(s.lines)["Today so far"] == "1.80 CCF"
    month = _values(s.month)
    assert month["Dec 1–10"] == "48.00 CCF"
    # 48 CCF × $10.2488/DTH × 0.090934 DTH/CCF, plus $6.75 × 10/31, all × 1.116 tax.
    expected = (48 * 10.2488 * 0.090934 + 6.75 * 10 / 31) * 1.116
    assert month["Cost est. (incl. tax)"] == f"${expected:,.2f}" == "$52.35"
    assert month["vs Nov 1–10"] == "no comparison"
    assert _values(s.lines)["Flowing now"] == "--"  # no raw states recorded


def test_gas_collector_problem_is_reported(recorder):
    recorder.state(GAS_COLLECTOR_PROBLEM, "on", NOW)
    recorder.state(GAS_COLLECTOR_STATUS, "stuck", NOW)

    assert gas_summary(recorder.conn, NOW).problem == "Gas collector on mrteeny reports a problem (status: stuck)."


def test_build_summaries_returns_all_three_in_order(recorder):
    assert [s.key for s in build_summaries(recorder.conn, NOW)] == ["electricity", "water", "gas"]


# --- gas_now (home_dashboard's tile) -------------------------------------------

def test_gas_now_on_the_first_day(recorder):
    _gas_first_day(recorder)

    g = gas_now(recorder.conn, NOW)

    assert g.today_ccf == pytest.approx(0.36)
    assert g.today_partial
    # Usage only, with taxes: 0.36 CCF × $10.2488/DTH × 0.090934 × 1.116.
    assert g.today_dollars == pytest.approx(0.36 * 10.2488 * 0.090934 * 1.116)
    assert g.flow_ft3_per_hour == pytest.approx(88)
    assert g.level == LEVEL_OK
    assert g.problem is None


def test_gas_now_without_data(recorder):
    g = gas_now(recorder.conn, NOW)

    assert (g.today_ccf, g.today_dollars, g.flow_ft3_per_hour) == (None, None, None)
    assert g.level == LEVEL_NO_DATA
    assert not g.today_partial


def test_gas_now_reports_a_collector_problem(recorder):
    recorder.state(GAS_COLLECTOR_PROBLEM, "on", NOW)
    recorder.state(GAS_COLLECTOR_STATUS, "no_radio", NOW)

    assert gas_now(recorder.conn, NOW).problem == "Gas collector on mrteeny reports a problem (status: no_radio)."
