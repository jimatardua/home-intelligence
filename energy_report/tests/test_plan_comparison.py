"""Tests for plan_comparison.py -- month-by-month standard vs. TOU."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from energy_report.archive_loader import HourlyReading
from energy_report.billing import compute_schedule1_cost, compute_tou_cost
from energy_report.disaggregation import disaggregate_hour
from energy_report.plan_comparison import PlanMonth, compare_plans_by_month
from energy_report.sensitivity import shift_ev_to_offpeak
from energy_report.tariffs import tariff_for_date

TZ = ZoneInfo("America/Denver")
SUMMER_ONPEAK_CENTS = 32.0834
SUMMER_OFFPEAK_CENTS = 7.1296
CUSTOMER_CHARGE = 12.00


def _readings(first: date, days: int, kwh: float = 1.0) -> list[HourlyReading]:
    out = []
    for d in range(days):
        day = first + timedelta(days=d)
        for h in range(24):
            start = datetime(day.year, day.month, day.day, h, tzinfo=TZ)
            out.append(HourlyReading(start_local=start, usage_kwh=kwh, source_date=day, fetched_at=start))
    return out


def _compare(readings, ev_by_hour=None):
    ev_by_hour = ev_by_hour or {}
    hours = [disaggregate_hour(r.start_local, r.usage_kwh, [], ev_by_hour.get(r.start_local, {})) for r in readings]
    return compare_plans_by_month(
        hours, compute_schedule1_cost(readings), compute_tou_cost(readings), {r.source_date for r in readings}
    )


def test_tariff_constants_are_the_ones_these_tests_assume():
    t = tariff_for_date(date(2026, 7, 13))
    assert (t.tou_summer_onpeak_cents, t.tou_summer_offpeak_cents, t.customer_charge_dollars) == (
        SUMMER_ONPEAK_CENTS,
        SUMMER_OFFPEAK_CENTS,
        CUSTOMER_CHARGE,
    )


def test_without_charging_the_shifted_column_equals_tou_as_used():
    readings = _readings(date(2026, 7, 1), 31)
    [m] = _compare(readings)
    assert m.ev_onpeak_kwh == 0.0
    assert m.tou_ev_offpeak == pytest.approx(m.tou)
    assert (m.year, m.month, m.days_observed, m.total_kwh) == (2026, 7, 31, 31 * 24)
    assert not m.partial


def test_onpeak_charging_is_counted_and_moved_to_offpeak():
    # Monday 2026-07-13, 6 pm and 7 pm: 5 kWh of house usage, 4 of it Jim's
    # car and 0.5 Irina's (unattributed metered charging counts too).
    readings = _readings(date(2026, 7, 13), 1)
    six, seven = datetime(2026, 7, 13, 18, tzinfo=TZ), datetime(2026, 7, 13, 19, tzinfo=TZ)
    readings = [
        HourlyReading(r.start_local, 5.0, r.source_date, r.fetched_at) if r.start_local in (six, seven) else r
        for r in readings
    ]
    ev = {six: {"jim": 4.0}, seven: {"irina": 0.5, "unattributed": 0.5}}
    [m] = _compare(readings, ev)
    assert m.ev_onpeak_kwh == pytest.approx(5.0)
    assert m.tou - m.tou_ev_offpeak == pytest.approx(5.0 * (SUMMER_ONPEAK_CENTS - SUMMER_OFFPEAK_CENTS) / 100)
    assert m.partial and m.days_observed == 1


def test_offpeak_charging_changes_nothing():
    readings = _readings(date(2026, 7, 13), 1, kwh=3.0)
    ev = {datetime(2026, 7, 13, 2, tzinfo=TZ): {"jim": 3.0}}
    [m] = _compare(readings, ev)
    assert m.ev_onpeak_kwh == 0.0
    assert m.tou_ev_offpeak == pytest.approx(m.tou)


def test_charging_above_the_hours_onpeak_usage_moves_only_what_was_billed():
    # Disaggregation can put more EV kWh in an hour than RMP recorded; only
    # the recorded on-peak kWh can move.
    six = datetime(2026, 7, 13, 18, tzinfo=TZ)
    readings = _readings(date(2026, 7, 13), 1)
    [m] = _compare(readings, {six: {"jim": 7.0}})
    assert m.ev_onpeak_kwh == pytest.approx(1.0)


def test_months_come_out_in_order_with_their_own_figures():
    readings = _readings(date(2026, 7, 30), 4)  # Jul 30-31, Aug 1-2
    months = _compare(readings)
    assert [(m.year, m.month, m.days_observed) for m in months] == [(2026, 7, 2), (2026, 8, 2)]
    for m in months:
        assert m.standard == pytest.approx(48 * 9.3199 / 100 + CUSTOMER_CHARGE)


def test_shift_with_no_cars_named_moves_every_ev_key():
    six = datetime(2026, 7, 13, 18, tzinfo=TZ)
    hours = [disaggregate_hour(six, 5.0, [], {"jim": 1.0, "irina": 1.0, "unattributed": 1.0})]
    [all_cars] = shift_ev_to_offpeak(hours)
    [jim_only] = shift_ev_to_offpeak(hours, ("jim",))
    assert (all_cars.onpeak_kwh, all_cars.offpeak_kwh) == (2.0, 3.0)
    assert (jim_only.onpeak_kwh, jim_only.offpeak_kwh) == (4.0, 1.0)


@pytest.mark.parametrize(("year", "month", "days", "label"), [(2026, 2, 28, "Feb 2026"), (2028, 2, 29, "Feb 2028")])
def test_plan_month_calendar(year, month, days, label):
    m = PlanMonth(year, month, days, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert (m.days_in_month, m.partial, m.label) == (days, False, label)
