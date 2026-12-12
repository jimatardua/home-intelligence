"""Tests for trends.py: battery health, drain while parked, and driving
efficiency against temperature."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from cars_dashboard.charging import HourCharge
from cars_dashboard.trends import (
    DayValue,
    ParkedStretch,
    complete_weeks,
    daily_medians,
    first_new_reading,
    full_range_points,
    last_complete_night,
    read_full_range,
    read_parked_stretch,
    read_parked_stretches,
    read_week_efficiency,
)
from energy_report.ha_recorder import NumericSample

from .conftest import JIM, NOW, local, parked_car, write_counter


def n(day, h, m, v):
    return NumericSample(at_local=local(2026, 12, day, h, m), value=v)


# --- battery health -------------------------------------------------------------


def test_full_range_points_pair_each_range_with_the_level_of_the_same_poll():
    ranges = [n(1, 10, 0, 240.0), n(1, 10, 10, 233.0)]
    # The level row of the 10:10 poll landed 2 seconds after the range row.
    levels = [n(1, 9, 0, 80.0), NumericSample(local(2026, 12, 1, 10, 10) + timedelta(seconds=2), 78.0)]
    points = full_range_points(ranges, levels)
    assert [round(v, 4) for _, v in points] == [300.0, round(233.0 * 100 / 78, 4)]


def test_full_range_points_skip_low_levels_and_gaps():
    ranges = [n(1, 10, 0, 100.0), n(1, 11, 0, None), n(1, 12, 0, 150.0)]
    levels = [n(1, 9, 0, 33.0), n(1, 11, 30, 50.0)]
    assert full_range_points(ranges, levels) == [(local(2026, 12, 1, 12), 300.0)]


def test_full_range_points_need_a_level_first():
    assert full_range_points([n(1, 10, 0, 240.0)], [n(1, 11, 0, 80.0)]) == []


def test_daily_medians_by_local_day():
    points = [(local(2026, 12, 1, 23), 300.0), (local(2026, 12, 1, 8), 310.0), (local(2026, 12, 1, 9), 290.0),
              (local(2026, 12, 2, 0, 30), 305.0)]
    assert daily_medians(points) == [DayValue(date(2026, 12, 1), 300.0), DayValue(date(2026, 12, 2), 305.0)]


def test_read_full_range(recorder):
    recorder.state(JIM.entity("sensor", "battery_level"), "80", local(2026, 12, 1, 9))
    recorder.state(JIM.entity("sensor", "battery_range"), "250.0", local(2026, 12, 1, 9))
    assert read_full_range(recorder.conn, JIM, local(2026, 12, 1), NOW) == [DayValue(date(2026, 12, 1), 312.5)]


# --- drain while parked ------------------------------------------------------------


def test_first_new_reading_skips_restated_values():
    samples = [n(2, 7, 0, None), n(2, 7, 30, 200.0), n(2, 8, 0, 199.4)]
    assert first_new_reading(samples, 200.0, local(2026, 12, 2, 7)) == samples[2]
    assert first_new_reading(samples[:2], 200.0, local(2026, 12, 2, 7)) is None


def test_first_new_reading_tracks_changes_before_the_morning():
    # The car woke at 2 AM (199.8), then its next new reading after 7 AM.
    samples = [n(2, 2, 0, 199.8), n(2, 8, 0, 199.8), n(2, 9, 0, 199.5)]
    assert first_new_reading(samples, 200.0, local(2026, 12, 2, 7)) == samples[2]


def _range(recorder, at, value):
    recorder.state(JIM.entity("sensor", "battery_range"), str(value), at)


def _night(recorder):
    parked_car(recorder, JIM, local(2026, 12, 1, 12))
    _range(recorder, local(2026, 12, 1, 18), 200.0)
    recorder.state(JIM.entity("sensor", "battery_range"), "unknown", local(2026, 12, 1, 23))
    _range(recorder, local(2026, 12, 1, 23, 1), 200.0)  # restated after a reload
    _range(recorder, local(2026, 12, 2, 8), 199.0)


def test_parked_stretch_from_evening_to_the_next_new_reading(recorder):
    _night(recorder)
    stretch = read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW)
    assert stretch == ParkedStretch(local(2026, 12, 1, 18), local(2026, 12, 2, 8), 1.0)
    assert stretch.hours == 14.0
    assert stretch.mi_per_day == pytest.approx(24 / 14)


def test_parked_stretch_not_at_home(recorder):
    _night(recorder)
    recorder.state(JIM.entity("device_tracker", "location"), "not_home", local(2026, 12, 2, 7, 50))
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_charged(recorder):
    _night(recorder)
    write_counter(recorder, JIM, local(2026, 12, 1, 17), [5.0])
    write_counter(recorder, JIM, local(2026, 12, 2, 1), [5.4])
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_charging_at_the_start(recorder):
    _night(recorder)
    recorder.state(JIM.entity("sensor", "charging"), "charging", local(2026, 12, 1, 17))
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_driven(recorder):
    _night(recorder)
    recorder.state(JIM.car.odometer_entity, "7320.0", local(2026, 12, 1, 17))
    recorder.state(JIM.car.odometer_entity, "7331.0", local(2026, 12, 2, 7, 59))
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_range_rose(recorder):
    parked_car(recorder, JIM, local(2026, 12, 1, 12))
    _range(recorder, local(2026, 12, 1, 18), 200.0)
    _range(recorder, local(2026, 12, 2, 8), 210.0)
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_minimum_length(recorder, monkeypatch):
    parked_car(recorder, JIM, local(2026, 12, 1, 12))
    _range(recorder, local(2026, 12, 1, 21, 59), 200.0)
    _range(recorder, local(2026, 12, 2, 3), 199.95)  # a wake at 3 AM doesn't end the stretch
    _range(recorder, local(2026, 12, 2, 7, 1), 199.9)
    stretch = read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW)
    assert stretch is not None and stretch.range_lost_mi == pytest.approx(0.1)  # 9 h
    monkeypatch.setattr("cars_dashboard.trends.STRETCH_MIN_HOURS", 10.0)
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_parked_stretch_waiting_for_the_morning_reading(recorder):
    parked_car(recorder, JIM, local(2026, 12, 1, 12))
    _range(recorder, local(2026, 12, 1, 18), 200.0)
    assert read_parked_stretch(recorder.conn, JIM, date(2026, 12, 1), NOW) is None


def test_a_multi_day_stretch_counts_once(recorder):
    parked_car(recorder, JIM, local(2026, 12, 1, 12))
    _range(recorder, local(2026, 12, 1, 18), 200.0)
    _range(recorder, local(2026, 12, 4, 8), 197.0)
    stretches = read_parked_stretches(recorder.conn, JIM, date(2026, 12, 3), 3, NOW)
    assert stretches == [ParkedStretch(local(2026, 12, 1, 18), local(2026, 12, 4, 8), 3.0)]
    assert stretches[0].mi_per_day == pytest.approx(3.0 * 24 / 62)


def test_last_complete_night():
    assert last_complete_night(local(2026, 12, 11, 15)) == date(2026, 12, 10)
    assert last_complete_night(local(2026, 12, 11, 6, 59)) == date(2026, 12, 9)


# --- efficiency against temperature -------------------------------------------------


def test_complete_weeks_are_monday_to_monday():
    weeks = complete_weeks(local(2026, 12, 11, 15), 2)  # a Friday
    assert weeks == [(local(2026, 11, 23), local(2026, 11, 30)), (local(2026, 11, 30), local(2026, 12, 7))]


def _week(recorder, miles):
    odo = JIM.car.odometer_entity
    recorder.state(odo, "1000.0", local(2026, 12, 14, 8))
    recorder.state(odo, str(1000.0 + miles), local(2026, 12, 20, 18))
    for h, t in ((9, 20.0), (17, 30.0)):
        recorder.state(JIM.entity("sensor", "outside_temperature"), str(t), local(2026, 12, 15, h))


def _hours(kwh):
    return [HourCharge(local(2026, 12, 16, 22).timestamp(), {"jim": kwh, "irina": 5.0}, {}, 0.0, True)]


def test_week_efficiency(recorder):
    _week(recorder, 150.0)
    recorder.state(JIM.car.odometer_entity, "999.0", local(2026, 12, 13, 8))  # history before the week
    w = read_week_efficiency(recorder.conn, JIM, local(2026, 12, 14), local(2026, 12, 21), _hours(50.0))
    assert (w.miles, w.kwh, w.avg_temp_f) == (151.0, 50.0, 25.0)
    assert w.mi_per_kwh == pytest.approx(3.02)


def test_week_efficiency_needs_full_history_enough_miles_and_charging(recorder):
    _week(recorder, 150.0)
    start, end = local(2026, 12, 14), local(2026, 12, 21)
    assert read_week_efficiency(recorder.conn, JIM, start, end, _hours(50.0)) is None  # odometer began mid-week
    recorder.state(JIM.car.odometer_entity, "1000.0", local(2026, 12, 13, 8))
    assert read_week_efficiency(recorder.conn, JIM, start, end, _hours(0.0)) is None
    assert read_week_efficiency(recorder.conn, JIM, start, end, _hours(50.0)) is not None


def test_week_efficiency_skips_a_short_week(recorder):
    _week(recorder, 99.0)
    recorder.state(JIM.car.odometer_entity, "1000.0", local(2026, 12, 13, 8))
    assert read_week_efficiency(recorder.conn, JIM, local(2026, 12, 14), local(2026, 12, 21), _hours(50.0)) is None
