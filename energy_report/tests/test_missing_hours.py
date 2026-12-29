from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from energy_report.missing_hours import MAX_GAP_HOURS, estimate_missing_hours

TZ = ZoneInfo("America/Denver")
DAY, NEXT_DAY = datetime(2026, 12, 8, tzinfo=TZ), datetime(2026, 12, 9, tzinfo=TZ)


def hour(h: int, day: datetime = DAY) -> datetime:
    return day + timedelta(hours=h)


def flat(*skip: int, kwh: float = 1.0) -> list[tuple[datetime, float]]:
    return [(hour(h), kwh) for h in range(24) if h not in skip]


def test_nothing_missing_needs_no_estimate():
    assert estimate_missing_hours(flat(), DAY, NEXT_DAY) == []


def test_a_gap_is_the_average_of_the_hours_either_side():
    reported = [(at, 3.0 if at.hour == 18 else kwh) for at, kwh in flat(16, 17)]
    assert estimate_missing_hours(reported, DAY, NEXT_DAY) == [(hour(16), 2.0), (hour(17), 2.0)]


def test_gaps_at_the_windows_edges_use_neighbors_outside_it():
    reported = [(hour(-1), 5.0), *flat(0, 23), (hour(24), 7.0)]
    assert estimate_missing_hours(reported, DAY, NEXT_DAY) == [(hour(0), 3.0), (hour(23), 4.0)]


def test_a_gap_with_nothing_after_it_uses_the_hour_before():
    assert estimate_missing_hours(flat(22, 23, kwh=1.5), DAY, NEXT_DAY) == [(hour(22), 1.5), (hour(23), 1.5)]


def test_an_outage_is_left_missing_all_the_way_through():
    def outage(length: int) -> list[tuple[datetime, float]]:
        return flat(*range(3, 3 + length))

    assert len(estimate_missing_hours(outage(MAX_GAP_HOURS), DAY, NEXT_DAY)) == MAX_GAP_HOURS
    assert estimate_missing_hours(outage(MAX_GAP_HOURS + 1), DAY, NEXT_DAY) == []


def test_an_open_ended_outage_is_left_missing():
    assert estimate_missing_hours(flat(*range(5, 24)), DAY, NEXT_DAY) == []


def test_no_data_at_all():
    assert estimate_missing_hours([], DAY, NEXT_DAY) == []


def test_the_skipped_spring_hour_is_not_missing():
    start, end = datetime(2027, 3, 14, tzinfo=TZ), datetime(2027, 3, 15, tzinfo=TZ)
    reported = [(datetime(2027, 3, 14, h, tzinfo=TZ), 1.0) for h in range(24) if h != 2]
    assert estimate_missing_hours(reported, start, end) == []


def test_the_repeated_autumn_hour_is_estimated():
    # RMP labels hours by wall clock, so 1 a.m. on Nov 1 arrives once, not twice.
    start, end = datetime(2026, 11, 1, tzinfo=TZ), datetime(2026, 11, 2, tzinfo=TZ)
    reported = [(datetime(2026, 11, 1, h, tzinfo=TZ), 1.0) for h in range(24)]
    [(at, kwh)] = estimate_missing_hours(reported, start, end)
    assert (at.hour, at.fold, kwh) == (1, 1, 1.0)
