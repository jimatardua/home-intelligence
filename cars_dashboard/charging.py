"""Home charging: how much energy each car took, what it cost, and the
Wall Connector right now.

Both cars charge only from the one Gen 3 Wall Connector (Jim, 2026-12-11),
so its lifetime energy meter is all of the cars' charging. It doesn't know
which car is plugged in, so each hour's metered energy is split between the
cars by how much each car's battery gained that hour.

What a battery gained comes from the car's own `charge_energy_added`
counter, which climbs through a charging session and restarts at the next.
A counter is used rather than integrating Fleet's `charger_power`, because
Fleet stops reporting when a car falls asleep, often minutes after a charge
finishes and before it reports 0 kW; HA then holds the charging power until
the car next wakes. Integrated, that invented 14-16 hours of 7 kW on each
of 2026-12-01 and 12-02. A counter can't drift that way: a missed reading
only delays an increase, it never makes one up.

Hours before the Wall Connector was added to HA (2026-12-11) have no meter:
their wall energy is the battery's gain divided by
ASSUMED_CHARGING_EFFICIENCY.

Cost is priced on the plan Jim is actually on, Rocky Mountain Power's
standard tiered Schedule 1 (not TOU), as what the charging added to the
month's bill: the energy charge for the house's usage, minus the energy
charge for the house's usage without the cars. That puts the cars' kWh in
whichever tiers they really pushed the bill into. Before taxes and fees.
"""

from __future__ import annotations

import calendar
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from energy_report.archive_loader import LOCAL_TZ, HourlyReading
from energy_report.billing import compute_schedule1_cost
from energy_report.ha_recorder import (
    MODE_SUM,
    NumericSample,
    get_last_known_state,
    get_last_numeric_reading,
    get_last_numeric_value_at_or_before,
    get_latest_state,
    get_numeric_sensor_samples,
    get_statistic_hourly_amounts,
)
from energy_report.tariffs import NoTariffVersionError
from utilities_dashboard.summary import ELECTRICITY_STATISTIC

from cars_dashboard.fleet import CHARGING_NOW, HOME_ZONE, CarStatus, FleetCar

WALL_ENERGY = "sensor.tesla_wall_connector_energy"  # lifetime kWh, total_increasing
WALL_STATUS = "sensor.tesla_wall_connector_status"
WALL_SESSION = "sensor.tesla_wall_connector_session_energy"
WALL_VOLTAGE = "sensor.tesla_wall_connector_grid_voltage"
WALL_HANDLE_TEMP = "sensor.tesla_wall_connector_handle_temperature"
WALL_CONNECTED = "binary_sensor.tesla_wall_connector_vehicle_connected"
WALL_CONTACTOR = "binary_sensor.tesla_wall_connector_contactor_closed"
# Not used: sensor.tesla_wall_connector_total_power adds a third phase this
# split-phase circuit doesn't have, and read 9.3 kW while the car drew 7.3
# (2026-12-11). The energy counter is the Wall Connector's own, and right.

# Wall energy per battery energy before the meter existed: Tesla's AC
# charging at 240 V / 32 A loses roughly 8-12% to the onboard charger and
# battery heating. The first metered session measured 93% (12.0 kWh from the
# wall, 11.1 kWh into Irina's battery, 2026-12-11).
ASSUMED_CHARGING_EFFICIENCY = 0.90

# The most a car can draw at home: a Gen 3 Wall Connector's 48 A at 240 V.
# Bounds how far back from a counter reading its increase is placed.
MAX_HOME_CHARGE_KW = 11.5

# Counter readings this close together came from Fleet's regular polling of
# a charging car: the energy went in evenly between them.
REGULAR_POLL = timedelta(minutes=30)

# How far before a window to read counter readings, for the baseline.
SAMPLE_LOOKBACK = timedelta(days=2)

# A car's charging efficiency is only shown when at least this share of its
# energy in the period was measured by the Wall Connector, not estimated.
EFFICIENCY_MIN_METERED_SHARE = 0.8

HOUR = 3600.0


# --- the battery counter ---------------------------------------------------------

@dataclass(frozen=True)
class CounterStep:
    prev_ts: float
    ts: float
    kwh: float
    new_session: bool


def counter_steps(samples: list[NumericSample]) -> list[CounterStep]:
    """The increases of a per-session counter (Tesla's charge_energy_added)
    between consecutive real readings. The first reading is the baseline.

    A drop to half or less of the previous value is a new session, whose
    value so far counts in full; a smaller dip is noise and is ignored
    (the counter only really goes down when it restarts).
    """
    steps: list[CounterStep] = []
    prev: NumericSample | None = None
    for s in samples:
        if s.value is None:
            continue
        if prev is None or prev.value is None:
            prev = s
            continue
        if s.value >= prev.value:
            if s.value > prev.value:
                steps.append(CounterStep(prev.at_local.timestamp(), s.at_local.timestamp(), s.value - prev.value, False))
            prev = s
        elif s.value <= prev.value / 2:
            if s.value > 0:
                steps.append(CounterStep(prev.at_local.timestamp(), s.at_local.timestamp(), s.value, True))
            prev = s
    return steps


def _spread(totals: dict[float, float], start: float, end: float, kwh: float) -> None:
    """Add `kwh` evenly over [start, end) into UTC-hour buckets."""
    if end <= start:
        hour = start - start % HOUR
        totals[hour] = totals.get(hour, 0.0) + kwh
        return
    t = start
    while t < end:
        hour = t - t % HOUR
        step_end = min(end, hour + HOUR)
        totals[hour] = totals.get(hour, 0.0) + kwh * (step_end - t) / (end - start)
        t = step_end


def battery_kwh_by_hour(samples: list[NumericSample]) -> dict[float, float]:
    """Battery energy gained per UTC hour (epoch-seconds keys).

    Fleet reads the counter every ~10 minutes while a car charges, so most
    steps are short and spread evenly over their interval. After a longer
    silence (the car slept) a step is placed where the charging must have
    happened, no wider than the time the energy takes at MAX_HOME_CHARGE_KW:
    just after the earlier reading if the session carried on (a car sleeps
    soon after it finishes), just before the later one if a new session
    began.
    """
    totals: dict[float, float] = {}
    for step in counter_steps(samples):
        gap = step.ts - step.prev_ts
        if gap <= REGULAR_POLL.total_seconds():
            _spread(totals, step.prev_ts, step.ts, step.kwh)
            continue
        width = min(gap, step.kwh / MAX_HOME_CHARGE_KW * HOUR)
        if step.new_session:
            _spread(totals, step.ts - width, step.ts, step.kwh)
        else:
            _spread(totals, step.prev_ts, step.prev_ts + width, step.kwh)
    return totals


def battery_samples(conn: sqlite3.Connection, car: FleetCar, start: datetime, end: datetime) -> list[NumericSample]:
    return get_numeric_sensor_samples(conn, car.entity("sensor", "charge_energy_added"), start, end)


# --- energy per hour -------------------------------------------------------------

@dataclass(frozen=True)
class HourCharge:
    hour_ts: float  # UTC epoch seconds of the hour's start
    by_car: dict[str, float]  # wall kWh per car key
    battery_by_car: dict[str, float]  # what each car's battery gained
    unattributed: float  # metered kWh no battery claimed
    metered: bool  # True: Wall Connector energy; False: estimated from the batteries

    @property
    def total(self) -> float:
        return sum(self.by_car.values()) + self.unattributed


def attribute_hours(
    battery_by_car: dict[str, dict[float, float]], wall: dict[float, float], start_ts: float, end_ts: float
) -> list[HourCharge]:
    """Every hour in [start_ts, end_ts) with any charging, oldest first.

    Where the Wall Connector has an hour, its energy is the truth, split by
    each car's share of that hour's battery gain (all of it to the one car
    if only one charged; "unattributed" if neither battery gained). Without
    a metered hour, each battery's gain / ASSUMED_CHARGING_EFFICIENCY.
    """
    hours = set(wall)
    for per_hour in battery_by_car.values():
        hours.update(per_hour)
    result: list[HourCharge] = []
    for h in sorted(t for t in hours if start_ts <= t < end_ts):
        battery = {car: per_hour.get(h, 0.0) for car, per_hour in battery_by_car.items()}
        battery_total = sum(battery.values())
        if h in wall:
            metered = max(wall[h], 0.0)
            if battery_total > 0:
                by_car = {car: metered * kwh / battery_total for car, kwh in battery.items()}
                unattributed = 0.0
            else:
                by_car = {car: 0.0 for car in battery}
                unattributed = metered
            hour = HourCharge(h, by_car, battery, unattributed, metered=True)
        else:
            by_car = {car: kwh / ASSUMED_CHARGING_EFFICIENCY for car, kwh in battery.items()}
            hour = HourCharge(h, by_car, battery, 0.0, metered=False)
        if hour.total > 0 or battery_total > 0:
            result.append(hour)
    return result


def read_hourly_charging(
    conn: sqlite3.Connection, cars: tuple[FleetCar, ...], start: datetime, end: datetime
) -> list[HourCharge]:
    battery = {car.key: battery_kwh_by_hour(battery_samples(conn, car, start - SAMPLE_LOOKBACK, end)) for car in cars}
    wall = {
        t.timestamp(): kwh for t, kwh in get_statistic_hourly_amounts(conn, WALL_ENERGY, start, end, MODE_SUM)
    }
    return attribute_hours(battery, wall, start.timestamp(), end.timestamp())


# Key, in charging_kwh_by_hour(), for metered energy no battery claimed.
UNATTRIBUTED = "unattributed"


def charging_kwh_by_hour(
    conn: sqlite3.Connection, cars: tuple[FleetCar, ...], start: datetime, end: datetime
) -> dict[float, dict[str, float]]:
    """Each charging hour in [start, end) -> wall kWh per car key, plus
    UNATTRIBUTED when the meter saw energy no battery claimed. Keyed by
    the hour's start in epoch seconds (not a local datetime: the two
    1 a.m. hours of the night DST ends compare equal as local times);
    hours with no charging are absent.

    The one source of EV energy for the energy report and the home
    dashboard, so every page counts the cars the same way as this one.
    """
    result: dict[float, dict[str, float]] = {}
    for hour in read_hourly_charging(conn, cars, start, end):
        by_car = dict(hour.by_car)
        if hour.unattributed > 0:
            by_car[UNATTRIBUTED] = hour.unattributed
        result[hour.hour_ts] = by_car
    return result


# --- cost ------------------------------------------------------------------------

def _energy_charge(kwh: float, month_first: date) -> float:
    """Schedule 1 standard energy charge for a month's total usage (no
    customer charge, no taxes), via the energy report's own billing code.

    The total is spread evenly over the month's days, so a month that spans
    a rate change (August 2026) bills each side at its own rates rather
    than putting everything on the first day's."""
    days = calendar.monthrange(month_first.year, month_first.month)[1]
    readings = []
    for day in range(1, days + 1):
        start = datetime(month_first.year, month_first.month, day, tzinfo=LOCAL_TZ)
        readings.append(HourlyReading(start_local=start, usage_kwh=kwh / days, source_date=start.date(), fetched_at=start))
    [month] = compute_schedule1_cost(readings)
    return month.energy_cost_dollars


def marginal_charging_cost(house_kwh: float, charging_kwh: float, month_first: date) -> float | None:
    """What `charging_kwh` added to a month whose whole-house usage was
    `house_kwh` (which includes the charging). None outside the tariff's
    dates."""
    house_kwh = max(house_kwh, charging_kwh)
    try:
        return _energy_charge(house_kwh, month_first) - _energy_charge(house_kwh - charging_kwh, month_first)
    except NoTariffVersionError:
        return None


# --- one period (a calendar month, or this month so far) ------------------------

@dataclass(frozen=True)
class CarPeriod:
    kwh: float  # from the wall
    metered_kwh: float  # the part of kwh the Wall Connector measured
    battery_kwh: float  # what the battery gained
    miles: float | None
    miles_from: datetime | None  # set when odometer history starts inside the period
    cost: float | None
    # The charging from miles_from on (the whole period when that's None),
    # so cost per mile and the gas comparison set miles against the
    # charging of the same span.
    driven_kwh: float
    driven_cost: float | None

    @property
    def efficiency(self) -> float | None:
        """Battery energy / wall energy, when the wall side is measured."""
        if self.kwh <= 0 or self.metered_kwh < EFFICIENCY_MIN_METERED_SHARE * self.kwh:
            return None
        return self.battery_kwh / self.kwh


@dataclass(frozen=True)
class PeriodSummary:
    label: str
    start: datetime
    end: datetime  # exclusive
    cars: dict[str, CarPeriod]
    unattributed_kwh: float
    cost: float | None  # all charging, unattributed included
    cost_note: str | None = None
    hours: list[HourCharge] = field(default_factory=list, repr=False)

    @property
    def total_kwh(self) -> float:
        return sum(c.kwh for c in self.cars.values()) + self.unattributed_kwh

    @property
    def estimated(self) -> bool:
        """True when some of the period's charging wasn't metered."""
        return any(not h.metered and h.total > 0 for h in self.hours)


def miles_between(
    conn: sqlite3.Connection, car: FleetCar, start: datetime, end: datetime
) -> tuple[float | None, datetime | None]:
    """(miles driven in [start, end), when odometer history begins if
    that's inside the window). Odometer recording began 2026-12-11."""
    entity = car.car.odometer_entity
    at_end = get_last_numeric_value_at_or_before(conn, entity, end)
    if at_end is None:
        return None, None
    at_start = get_last_numeric_value_at_or_before(conn, entity, start)
    if at_start is not None:
        return max(at_end[0] - at_start[0], 0.0), None
    for sample in get_numeric_sensor_samples(conn, entity, start, end):
        if sample.value is not None:
            return max(at_end[0] - sample.value, 0.0), sample.at_local
    return None, None


def _house_kwh(conn: sqlite3.Connection, hours: list[HourCharge], start: datetime, end: datetime) -> float | None:
    """The house's usage for the period: RMP's posted hours, plus the
    charging in the hours RMP hasn't posted yet (it lags a day or two, and
    the charging is part of the house's usage). None if nothing is posted."""
    posted = get_statistic_hourly_amounts(conn, ELECTRICITY_STATISTIC, start, end, MODE_SUM)
    if not posted:
        return None
    last_posted_ts = max(t.timestamp() for t, _ in posted)
    unposted_charging = sum(h.total for h in hours if h.hour_ts > last_posted_ts)
    return sum(kwh for _, kwh in posted) + unposted_charging


def summarize_period(
    conn: sqlite3.Connection,
    cars: tuple[FleetCar, ...],
    label: str,
    start: datetime,
    end: datetime,
    all_hours: list[HourCharge],
) -> PeriodSummary:
    """One calendar month (start = its first midnight). `all_hours` may
    cover more than the period; only its hours are used."""
    hours = [h for h in all_hours if start.timestamp() <= h.hour_ts < end.timestamp()]
    charging_kwh = sum(h.total for h in hours)

    cost: float | None = 0.0
    cost_note: str | None = None
    if charging_kwh > 0:
        house = _house_kwh(conn, hours, start, end)
        if house is None:
            cost, cost_note = None, "no house usage posted yet"
        else:
            cost = marginal_charging_cost(house, charging_kwh, start.date())

    def share_of_cost(kwh: float) -> float | None:
        """A car's part of the month's marginal cost, by its kWh."""
        if cost is None:
            return None
        return 0.0 if charging_kwh <= 0 else cost * kwh / charging_kwh

    periods: dict[str, CarPeriod] = {}
    for car in cars:
        kwh = sum(h.by_car.get(car.key, 0.0) for h in hours)
        miles, miles_from = miles_between(conn, car, start, end)
        if miles_from is None:
            driven_kwh = kwh
        else:
            # Hours that end after the first odometer reading.
            driven_kwh = sum(h.by_car.get(car.key, 0.0) for h in hours
                             if h.hour_ts + HOUR > miles_from.timestamp())
        periods[car.key] = CarPeriod(
            kwh=kwh,
            metered_kwh=sum(h.by_car.get(car.key, 0.0) for h in hours if h.metered),
            battery_kwh=sum(h.battery_by_car.get(car.key, 0.0) for h in hours),
            miles=miles,
            miles_from=miles_from,
            cost=share_of_cost(kwh),
            driven_kwh=driven_kwh,
            driven_cost=share_of_cost(driven_kwh),
        )
    return PeriodSummary(
        label=label,
        start=start,
        end=end,
        cars=periods,
        unattributed_kwh=sum(h.unattributed for h in hours),
        cost=cost,
        cost_note=cost_note,
        hours=hours,
    )


def month_start(d: date) -> datetime:
    return datetime(d.year, d.month, 1, tzinfo=LOCAL_TZ)


def previous_month_start(d: date) -> datetime:
    return month_start(d.replace(day=1) - timedelta(days=1))


# --- daily charging for the trend bars ------------------------------------------

@dataclass(frozen=True)
class DayCharge:
    day: date
    by_car: dict[str, float]
    unattributed: float
    estimated: bool  # some of the day's charging wasn't metered


def daily_charging(hours: list[HourCharge], first: date, last: date, car_keys: list[str]) -> list[DayCharge]:
    """Wall kWh per local day, first..last inclusive (a day without
    charging is 0: the batteries and the meter say nothing was drawn)."""
    days: dict[date, DayCharge] = {}
    d = first
    while d <= last:
        days[d] = DayCharge(d, {k: 0.0 for k in car_keys}, 0.0, False)
        d += timedelta(days=1)
    for h in hours:
        day = datetime.fromtimestamp(h.hour_ts, LOCAL_TZ).date()
        if day not in days:
            continue
        cur = days[day]
        days[day] = DayCharge(
            day,
            {k: cur.by_car[k] + h.by_car.get(k, 0.0) for k in car_keys},
            cur.unattributed + h.unattributed,
            cur.estimated or (not h.metered and h.total > 0),
        )
    return list(days.values())


# --- the Wall Connector now ----------------------------------------------------

@dataclass(frozen=True)
class WallConnectorNow:
    responding: bool  # False when HA's latest Wall Connector state is a gap
    status: str | None  # e.g. "charging", "connected", "not_connected"
    vehicle_connected: bool | None
    contactor_closed_at: datetime | None  # when it last started delivering power, if it is now
    session_kwh: float | None
    lifetime_kwh: float | None
    voltage: float | None
    handle_temp_f: float | None
    car_label: str | None  # which car it's feeding, when that can be told


def plugged_in_car(statuses: list[CarStatus]) -> str | None:
    """Which car the Wall Connector is feeding: the one car Fleet says is
    charging; failing that, the one car at home in a charging state other
    than unplugged. None when it can't be told (or nobody's plugged in)."""
    charging = [s for s in statuses if s.charging in CHARGING_NOW]
    if len(charging) == 1:
        return charging[0].car.label
    if charging:
        return None
    plugged = [s for s in statuses if s.location == HOME_ZONE and s.charging not in (None, "disconnected")]
    return plugged[0].car.label if len(plugged) == 1 else None


def read_wall_connector(conn: sqlite3.Connection, now: datetime, statuses: list[CarStatus]) -> WallConnectorNow:
    def number(entity_id: str) -> float | None:
        return get_last_numeric_reading(conn, entity_id, now).value

    responding = get_latest_state(conn, WALL_ENERGY) is not None
    connected = get_latest_state(conn, WALL_CONNECTED)
    contactor = get_last_known_state(conn, WALL_CONTACTOR)
    closed_at = contactor.at_local if responding and contactor and contactor.state == "on" else None
    return WallConnectorNow(
        responding=responding,
        status=get_latest_state(conn, WALL_STATUS) if responding else None,
        vehicle_connected=None if connected is None else connected == "on",
        contactor_closed_at=closed_at,
        session_kwh=number(WALL_SESSION) if responding else None,
        lifetime_kwh=number(WALL_ENERGY),
        voltage=number(WALL_VOLTAGE) if responding else None,
        handle_temp_f=number(WALL_HANDLE_TEMP) if responding else None,
        car_label=plugged_in_car(statuses) if closed_at or connected == "on" else None,
    )
