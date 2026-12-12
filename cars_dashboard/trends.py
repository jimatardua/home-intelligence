"""The slow-moving numbers: battery health, overnight drain, and driving
efficiency against outside temperature.

Each is an estimate from Tesla Fleet's sparse readings (only while a car is
awake, only when a value changes); docs/cars-dashboard.md lists their
limits.
"""

from __future__ import annotations

import sqlite3
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from energy_report.archive_loader import LOCAL_TZ
from energy_report.ha_recorder import (
    NumericSample,
    get_last_known_state,
    get_last_numeric_value_at_or_before,
    get_numeric_sensor_samples,
)

from cars_dashboard.charging import SAMPLE_LOOKBACK, HourCharge, battery_samples, counter_steps, miles_between
from cars_dashboard.fleet import CHARGING_NOW, HOME_ZONE, FleetCar

# --- battery health: estimated range at 100% ------------------------------------

# Range is only scaled up from readings at or above this charge level: the
# level is a whole percent, so at 20% its rounding alone moves the estimate
# by 2.5%, at 40% by 1.25%.
FULL_RANGE_MIN_LEVEL = 40.0

# A range row and the level row from the same Fleet poll can land a moment
# apart, in either order.
PAIR_SLACK = timedelta(seconds=60)


@dataclass(frozen=True)
class DayValue:
    day: date
    value: float


def full_range_points(
    range_samples: list[NumericSample], level_samples: list[NumericSample]
) -> list[tuple[datetime, float]]:
    """(time, range / level x 100) for each range reading, using the level
    in force at that moment (allowing PAIR_SLACK for the same poll)."""
    levels = [s for s in level_samples if s.value is not None]
    points: list[tuple[datetime, float]] = []
    i = -1
    for r in range_samples:
        if r.value is None:
            continue
        while i + 1 < len(levels) and levels[i + 1].at_local <= r.at_local + PAIR_SLACK:
            i += 1
        if i < 0:
            continue
        level = levels[i].value
        if level is None or level < FULL_RANGE_MIN_LEVEL:
            continue
        points.append((r.at_local, r.value * 100.0 / level))
    return points


def daily_medians(points: list[tuple[datetime, float]]) -> list[DayValue]:
    by_day: dict[date, list[float]] = {}
    for at, value in points:
        by_day.setdefault(at.astimezone(LOCAL_TZ).date(), []).append(value)
    return [DayValue(day, statistics.median(values)) for day, values in sorted(by_day.items())]


def read_full_range(conn: sqlite3.Connection, car: FleetCar, start: datetime, end: datetime) -> list[DayValue]:
    ranges = get_numeric_sensor_samples(conn, car.entity("sensor", "battery_range"), start, end)
    levels = get_numeric_sensor_samples(conn, car.entity("sensor", "battery_level"), start - timedelta(days=1), end)
    return daily_medians(full_range_points(ranges, levels))


# --- drain while parked ----------------------------------------------------------
#
# Battery % is a whole number and barely moves overnight, so drain is
# measured in rated range (reported to 0.01 mi). HA writes a row only when
# a value changes and Fleet reports only while the car is awake, so one
# night can't be measured on its own: a stretch runs from the last range
# reading before 10 PM to the first one after 7 AM (when the car next
# wakes), and its loss is scaled to a day. A car left a few days gives one
# long stretch, counted once.

NIGHT_START_HOUR = 22  # 10 PM
NIGHT_END_HOUR = 7  # 7 AM next day
STRETCH_MIN_HOURS = 6.0
STRETCH_MAX_WAIT = timedelta(days=4)  # how long after 7 AM to look for the next reading
DRIVEN_MI = 0.5  # odometer movement that means the car was driven


@dataclass(frozen=True)
class ParkedStretch:
    start: datetime
    end: datetime
    range_lost_mi: float

    @property
    def hours(self) -> float:
        return (self.end.timestamp() - self.start.timestamp()) / 3600.0

    @property
    def mi_per_day(self) -> float:
        return self.range_lost_mi * 24.0 / self.hours


def _at(d: date, hour: int) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=LOCAL_TZ)


def _at_home(conn: sqlite3.Connection, car: FleetCar, at: datetime) -> bool:
    where = get_last_known_state(conn, car.entity("device_tracker", "location"), at)
    return where is not None and where.state == HOME_ZONE


def first_new_reading(samples: list[NumericSample], value: float, after: datetime) -> NumericSample | None:
    """The first reading after `after` that differs from the last real value
    before it (starting from `value`). An integration reload makes HA write
    the unchanged value again, which says nothing about the car; a car that
    wakes reports its range afresh, to the hundredth of a mile."""
    last = value
    for s in samples:
        if s.value is None:
            continue
        if s.at_local > after and s.value != last:
            return s
        last = s.value
    return None


def read_parked_stretch(
    conn: sqlite3.Connection, car: FleetCar, night_of: date, now: datetime
) -> ParkedStretch | None:
    """The parked stretch spanning the night of `night_of`, or None when it
    doesn't qualify: away at either end, charging (or charged) during it,
    driven, a reading missing, or too short."""
    t0 = _at(night_of, NIGHT_START_HOUR)
    t1 = _at(night_of + timedelta(days=1), NIGHT_END_HOUR)
    range_entity = car.entity("sensor", "battery_range")
    before = get_last_numeric_value_at_or_before(conn, range_entity, t0)
    if before is None:
        return None
    after = first_new_reading(
        get_numeric_sensor_samples(conn, range_entity, before[1], min(t1 + STRETCH_MAX_WAIT, now)), before[0], t1
    )
    if after is None or after.value is None:
        return None
    start, end = before[1], after.at_local
    lost = before[0] - after.value
    if lost < 0 or (end.timestamp() - start.timestamp()) / 3600.0 < STRETCH_MIN_HOURS:
        return None
    if not (_at_home(conn, car, start) and _at_home(conn, car, end)):
        return None
    charging = get_last_known_state(conn, car.entity("sensor", "charging"), start)
    if charging is not None and charging.state in CHARGING_NOW:
        return None
    if any(step.ts > start.timestamp() for step in counter_steps(battery_samples(conn, car, start - SAMPLE_LOOKBACK, end))):
        return None  # the battery gained energy: it charged
    odo0 = get_last_numeric_value_at_or_before(conn, car.car.odometer_entity, start)
    odo1 = get_last_numeric_value_at_or_before(conn, car.car.odometer_entity, end)
    if odo0 and odo1 and odo1[0] - odo0[0] > DRIVEN_MI:
        return None
    return ParkedStretch(start, end, lost)


def read_parked_stretches(
    conn: sqlite3.Connection, car: FleetCar, last_night: date, nights: int, now: datetime
) -> list[ParkedStretch]:
    """Qualifying stretches spanning the `nights` nights ending `last_night`,
    oldest first, each once. A car left for days is one stretch however many
    nights it spans; two nights ending at the same reading keep the earlier
    (longer) stretch."""
    found: dict[float, ParkedStretch] = {}
    for i in range(nights - 1, -1, -1):
        stretch = read_parked_stretch(conn, car, last_night - timedelta(days=i), now)
        if stretch is not None:
            found.setdefault(stretch.end.timestamp(), stretch)
    return list(found.values())


def last_complete_night(now: datetime) -> date:
    """The evening date of the latest night that has ended (7 AM passed)."""
    local = now.astimezone(LOCAL_TZ)
    ended_today = local.hour >= NIGHT_END_HOUR
    return local.date() - timedelta(days=1 if ended_today else 2)


# --- driving efficiency against temperature -------------------------------------

# A week needs this many miles before its mi/kWh is worth plotting.
EFFICIENCY_MIN_MILES = 100.0


@dataclass(frozen=True)
class WeekEfficiency:
    week_start: date  # a Monday
    miles: float
    kwh: float
    avg_temp_f: float | None

    @property
    def mi_per_kwh(self) -> float:
        return self.miles / self.kwh


def complete_weeks(now: datetime, count: int) -> list[tuple[datetime, datetime]]:
    """The last `count` complete Monday-to-Monday weeks, oldest first."""
    today = now.astimezone(LOCAL_TZ).date()
    this_monday = today - timedelta(days=today.weekday())
    weeks = []
    for i in range(count, 0, -1):
        start = this_monday - timedelta(weeks=i)
        weeks.append((_at(start, 0), _at(start + timedelta(weeks=1), 0)))
    return weeks


def read_week_efficiency(
    conn: sqlite3.Connection, car: FleetCar, start: datetime, end: datetime, hours: list[HourCharge]
) -> WeekEfficiency | None:
    """None when the week can't give a fair number: under
    EFFICIENCY_MIN_MILES, odometer history starting mid-week, or no
    charging to divide by."""
    miles, miles_from = miles_between(conn, car, start, end)
    if miles is None or miles_from is not None or miles < EFFICIENCY_MIN_MILES:
        return None
    kwh = sum(h.by_car.get(car.key, 0.0) for h in hours if start.timestamp() <= h.hour_ts < end.timestamp())
    if kwh <= 0:
        return None
    temps = [
        s.value
        for s in get_numeric_sensor_samples(conn, car.entity("sensor", "outside_temperature"), start, end)
        if s.value is not None
    ]
    return WeekEfficiency(start.date(), miles, kwh, statistics.fmean(temps) if temps else None)
