"""Tests for ha_recorder.py's long-term statistics readers.

The fixture mirrors the columns of HA's real `statistics`,
`statistics_short_term` and `statistics_meta` tables that the readers use
(confirmed against domus's database, 2026-12-11).
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from energy_report.ha_recorder import (
    MODE_REGISTER,
    MODE_SUM,
    StatisticPoint,
    get_daily_usage,
    get_latest_statistic_time,
    get_numeric_change,
    get_statistic_hourly_amounts,
    statistic_increments,
)

TZ = ZoneInfo("America/Denver")
GAS = "sensor.gas_meter_total"


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT)")
    for table in ("statistics", "statistics_short_term"):
        c.execute(f"CREATE TABLE {table} (metadata_id INTEGER, start_ts REAL, state REAL, sum REAL)")
    c.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    c.execute("CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL, attributes_id INTEGER)")
    c.execute("INSERT INTO statistics_meta VALUES (1, ?)", (GAS,))
    yield c
    c.close()


def _local(y, mo, d, h=0, mi=0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


def _hourly(c, start: datetime, values: list[tuple[float | None, float | None]], meta_id: int = 1) -> None:
    """One hourly row per (state, sum), consecutive hours from `start`."""
    for i, (state, total) in enumerate(values):
        c.execute(
            "INSERT INTO statistics VALUES (?, ?, ?, ?)",
            (meta_id, start.timestamp() + i * 3600, state, total),
        )


def _short(c, start: datetime, values: list[tuple[float, float]], meta_id: int = 1) -> None:
    for i, (state, total) in enumerate(values):
        c.execute(
            "INSERT INTO statistics_short_term VALUES (?, ?, ?, ?)",
            (meta_id, start.timestamp() + i * 300, state, total),
        )


def _sums(start_sum: float, per_hour: float, hours: int) -> list[tuple[float, float]]:
    return [(None, start_sum + per_hour * (i + 1)) for i in range(hours)]


# --- statistic_increments -------------------------------------------------

def _p(i, state=None, total=None):
    return StatisticPoint(start_ts=i * 3600.0, period_seconds=3600, state=state, sum=total)


def test_sum_mode_takes_differences_and_skips_the_baseline():
    points = [_p(0, total=10), _p(1, total=12), _p(2, total=15)]

    assert [i.amount for i in statistic_increments(points, MODE_SUM)] == [2, 3]


def test_sum_mode_drops_a_negative_change():
    points = [_p(0, total=10), _p(1, total=8), _p(2, total=9)]

    assert [i.amount for i in statistic_increments(points, MODE_SUM)] == [1]


def test_coverage_excludes_a_gap_before_the_point():
    # Two missing hours between hour 0 and hour 3 (RMP drops hours).
    points = [_p(0, total=10), _p(3, total=11)]

    [inc] = statistic_increments(points, MODE_SUM)

    assert inc.amount == 1
    assert inc.covered_seconds == 3600


def test_sum_mode_skips_missing_sums():
    points = [_p(0, total=10), _p(1, total=None), _p(2, total=12)]

    assert statistic_increments(points, MODE_SUM) == []


def test_register_mode_treats_a_decrease_as_a_restart():
    # The water billing register at a cycle start: 14.03 -> 0 -> 0.25.
    points = [_p(0, state=14.0), _p(1, state=0.0), _p(2, state=0.25)]

    assert [i.amount for i in statistic_increments(points, MODE_REGISTER)] == [0.0, 0.25]


def test_unknown_mode_is_rejected():
    with pytest.raises(ValueError):
        statistic_increments([], "average")


# --- get_daily_usage --------------------------------------------------------

def test_daily_totals_use_the_row_before_the_window_as_baseline(conn):
    _hourly(conn, _local(2026, 12, 9, 23), [(None, 100.0)])
    _hourly(conn, _local(2026, 12, 10), _sums(100.0, 0.5, 24))

    [day] = get_daily_usage(conn, GAS, date(2026, 12, 10), date(2026, 12, 10), now=_local(2026, 12, 12))

    assert day.amount == pytest.approx(12.0)
    assert day.covered_hours == 24
    assert day.expected_hours == 24
    assert day.complete


def test_a_day_without_data_is_a_gap_not_zero(conn):
    _hourly(conn, _local(2026, 12, 9, 23), [(None, 100.0)])
    _hourly(conn, _local(2026, 12, 11), _sums(100.0, 1.0, 3))

    days = get_daily_usage(conn, GAS, date(2026, 12, 10), date(2026, 12, 11), now=_local(2026, 12, 11, 3))

    assert days[0].amount is None
    assert not days[0].complete
    assert days[1].amount == pytest.approx(3.0)


def test_partial_day_is_not_complete(conn):
    _hourly(conn, _local(2026, 12, 9, 23), [(None, 0.0)])
    _hourly(conn, _local(2026, 12, 10), _sums(0.0, 1.0, 10))

    [day] = get_daily_usage(conn, GAS, date(2026, 12, 10), date(2026, 12, 10), now=_local(2026, 12, 12))

    assert day.amount == pytest.approx(10.0)
    assert day.covered_hours == 10
    assert not day.complete


def test_today_expects_only_the_elapsed_hours(conn):
    _hourly(conn, _local(2026, 12, 10, 23), [(None, 0.0)])
    _hourly(conn, _local(2026, 12, 11), _sums(0.0, 1.0, 6))

    [day] = get_daily_usage(conn, GAS, date(2026, 12, 11), date(2026, 12, 11), now=_local(2026, 12, 11, 6))

    assert day.expected_hours == 6
    assert day.complete


def test_short_term_rows_extend_past_the_last_hourly_row_without_double_counting(conn):
    _hourly(conn, _local(2026, 12, 10, 23), [(None, 0.0)])
    _hourly(conn, _local(2026, 12, 11), _sums(0.0, 1.0, 2))  # through 02:00
    # Short-term rows inside the hourly period must be ignored...
    _short(conn, _local(2026, 12, 11, 1), [(0, 1.5)])
    # ...and those after it (02:00, 02:05) added.
    _short(conn, _local(2026, 12, 11, 2), [(0, 2.2), (0, 2.5)])

    [day] = get_daily_usage(
        conn, GAS, date(2026, 12, 11), date(2026, 12, 11), now=_local(2026, 12, 11, 2, 10)
    )

    assert day.amount == pytest.approx(2.5)
    assert day.covered_hours == pytest.approx(2 + 10 / 60)
    assert day.complete


def test_a_brand_new_statistic_uses_its_first_short_term_row_as_baseline(conn):
    # Gas went live at 08:30: only 5-minute rows exist.
    _short(conn, _local(2026, 12, 11, 8, 30), [(0, 0.0), (0, 0.05), (0, 0.18)])

    [day] = get_daily_usage(
        conn, GAS, date(2026, 12, 11), date(2026, 12, 11), now=_local(2026, 12, 11, 8, 45)
    )

    assert day.amount == pytest.approx(0.18)
    assert day.covered_hours == pytest.approx(10 / 60)
    assert not day.complete


def test_first_hourly_row_of_a_new_statistic_keeps_its_usage(conn):
    # Gas went live at 08:30. By 09:10 the 08:00 hour is compiled; the
    # 5-minute rows inside it are still kept, and the earliest is the baseline.
    _short(conn, _local(2026, 12, 11, 8, 30), [(0, 0.0), (0, 0.05), (0, 0.10)])
    _hourly(conn, _local(2026, 12, 11, 8), [(None, 0.18)])
    _short(conn, _local(2026, 12, 11, 9), [(0, 0.20)])

    [day] = get_daily_usage(
        conn, GAS, date(2026, 12, 11), date(2026, 12, 11), now=_local(2026, 12, 11, 9, 10)
    )

    assert day.amount == pytest.approx(0.20)
    # 08:35 (end of the baseline row) to 09:05.
    assert day.covered_hours == pytest.approx(0.5)


def test_spring_forward_day_has_23_hours(conn):
    start = _local(2026, 3, 8)
    _hourly(conn, start - timedelta(hours=1), [(None, 0.0)])
    _hourly(conn, start, _sums(0.0, 1.0, 23))

    [day] = get_daily_usage(conn, GAS, date(2026, 3, 8), date(2026, 3, 8), now=_local(2026, 3, 10))

    assert day.expected_hours == 23
    assert day.amount == pytest.approx(23.0)
    assert day.complete


def test_fall_back_day_has_25_hours_and_the_next_day_starts_clean(conn):
    start = _local(2026, 11, 1)
    _hourly(conn, start - timedelta(hours=1), [(None, 0.0)])
    _hourly(conn, start, _sums(0.0, 1.0, 25 + 24))

    days = get_daily_usage(conn, GAS, date(2026, 11, 1), date(2026, 11, 2), now=_local(2026, 11, 5))

    assert [d.expected_hours for d in days] == [25, 24]
    assert [d.amount for d in days] == [pytest.approx(25.0), pytest.approx(24.0)]
    assert all(d.complete for d in days)


def test_register_mode_across_a_billing_cycle_reset(conn):
    _hourly(conn, _local(2026, 12, 8, 23), [(14.03, 38.54)])
    _hourly(conn, _local(2026, 12, 9), [(0.0, 24.51)] * 8 + [(0.25, 24.76)] * 16)

    [day_sum] = get_daily_usage(conn, GAS, date(2026, 12, 9), date(2026, 12, 9), now=_local(2026, 12, 11))
    [day_reg] = get_daily_usage(
        conn, GAS, date(2026, 12, 9), date(2026, 12, 9), now=_local(2026, 12, 11), mode=MODE_REGISTER
    )

    # HA's sum fell by 14 at the reset, so sum mode loses that hour entirely;
    # the register reading is the real 0.25.
    assert day_reg.amount == pytest.approx(0.25)
    assert day_sum.amount == pytest.approx(0.25)


def test_unknown_statistic_gives_gaps(conn):
    days = get_daily_usage(conn, "sensor.nope", date(2026, 12, 1), date(2026, 12, 2), now=_local(2026, 12, 5))

    assert [d.amount for d in days] == [None, None]


def test_reversed_range_is_empty(conn):
    assert get_daily_usage(conn, GAS, date(2026, 12, 2), date(2026, 12, 1), now=_local(2026, 12, 5)) == []


# --- get_statistic_hourly_amounts ------------------------------------------

def test_hourly_amounts_are_local_hour_starts_without_the_baseline(conn):
    _hourly(conn, _local(2026, 12, 9, 23), [(None, 5.0)])
    _hourly(conn, _local(2026, 12, 10), _sums(5.0, 0.5, 2))
    _short(conn, _local(2026, 12, 10, 2), [(0, 6.5)])  # ignored: not a whole hour

    amounts = get_statistic_hourly_amounts(conn, GAS, _local(2026, 12, 10), _local(2026, 12, 11))

    assert amounts == [(_local(2026, 12, 10, 0), pytest.approx(0.5)), (_local(2026, 12, 10, 1), pytest.approx(0.5))]
    assert amounts[0][0].tzinfo == TZ


# --- get_latest_statistic_time ---------------------------------------------

def test_latest_time_is_the_end_of_the_newest_period(conn):
    _hourly(conn, _local(2026, 12, 11, 7), [(None, 1.0)])
    assert get_latest_statistic_time(conn, GAS) == _local(2026, 12, 11, 8)

    _short(conn, _local(2026, 12, 11, 8, 20), [(0, 1.1)])
    assert get_latest_statistic_time(conn, GAS) == _local(2026, 12, 11, 8, 25)


def test_latest_time_is_none_without_data(conn):
    assert get_latest_statistic_time(conn, GAS) is None
    assert get_latest_statistic_time(conn, "sensor.nope") is None


# --- get_numeric_change -----------------------------------------------------

def _state(c, value: str, at: datetime) -> None:
    c.execute("INSERT OR IGNORE INTO states_meta VALUES (1, ?)", (GAS,))
    c.execute("INSERT INTO states (metadata_id, state, last_updated_ts) VALUES (1, ?, ?)", (value, at.timestamp()))


def test_numeric_change_uses_values_at_or_before_each_end(conn):
    _state(conn, "1793.40", _local(2026, 12, 11, 8, 0))
    _state(conn, "1793.44", _local(2026, 12, 11, 8, 20))
    _state(conn, "1793.60", _local(2026, 12, 11, 8, 40))

    change = get_numeric_change(conn, GAS, _local(2026, 12, 11, 8, 10), _local(2026, 12, 11, 8, 45))

    assert change == pytest.approx(0.20)


@pytest.mark.parametrize(
    "states",
    [
        [("1793.6", 0), ("1793.4", 30)],  # fell: a reset, not usage
        [("unavailable", 0), ("1793.4", 30)],  # no value at the start
        [],  # no states at all
    ],
)
def test_numeric_change_is_none_when_not_meaningful(conn, states):
    for value, minute in states:
        _state(conn, value, _local(2026, 12, 11, 8, minute))

    assert get_numeric_change(conn, GAS, _local(2026, 12, 11, 8, 10), _local(2026, 12, 11, 8, 45)) is None
