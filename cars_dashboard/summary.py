"""Everything on the Cars page, read from HA's recorder in one pass.

The page is generated every 5 minutes by generate_dashboard.py; this module
only gathers values, and render.py words and lays them out.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from energy_report.archive_loader import LOCAL_TZ
from tire_rotation.rotations import RotationLogError, load_rotations, read_status

from cars_dashboard.charging import (
    DayCharge,
    PeriodSummary,
    WallConnectorNow,
    daily_charging,
    month_start,
    previous_month_start,
    read_hourly_charging,
    read_wall_connector,
    summarize_period,
)
from cars_dashboard.fleet import FLEET_CARS, CarStatus, FleetCar, read_car_status
from cars_dashboard.trends import (
    DayValue,
    ParkedStretch,
    WeekEfficiency,
    complete_weeks,
    last_complete_night,
    read_full_range,
    read_parked_stretches,
    read_week_efficiency,
)

TREND_DAYS = 30  # daily charging bars
DRAIN_NIGHTS = 30
EFFICIENCY_WEEKS = 12
HEALTH_DAYS = 180  # recorder history goes back to 2026-07-13; it keeps 365 days


@dataclass(frozen=True)
class CarsPage:
    generated_at: datetime
    cars: tuple[FleetCar, ...]
    statuses: list[CarStatus]
    tire_log_error: bool
    wall: WallConnectorNow
    this_month: PeriodSummary
    last_month: PeriodSummary
    daily: list[DayCharge]
    full_range: dict[str, list[DayValue]]
    parked: dict[str, list[ParkedStretch]]
    efficiency: dict[str, list[WeekEfficiency]]
    first_metered: datetime | None  # the first hour the Wall Connector measured, in the window


def build_page(
    conn: sqlite3.Connection, now: datetime, tire_log: Path, cars: tuple[FleetCar, ...] = FLEET_CARS
) -> CarsPage:
    now = now.astimezone(LOCAL_TZ)
    today = now.date()

    try:
        rotations = load_rotations(tire_log)
        tire_log_error = False
    except RotationLogError:
        rotations, tire_log_error = None, True
    statuses = [
        read_car_status(conn, car, now, None if rotations is None else read_status(conn, rotations, car.car, now))
        for car in cars
    ]

    this_start = month_start(today)
    last_start = previous_month_start(today)
    weeks = complete_weeks(now, EFFICIENCY_WEEKS)
    window_start = min(last_start, now - timedelta(days=TREND_DAYS), weeks[0][0])
    hours = read_hourly_charging(conn, cars, window_start, now)
    first_metered = next((h for h in hours if h.metered), None)

    return CarsPage(
        generated_at=now,
        cars=cars,
        statuses=statuses,
        tire_log_error=tire_log_error,
        wall=read_wall_connector(conn, now, statuses),
        this_month=summarize_period(conn, cars, f"{this_start:%B} so far", this_start, now, hours),
        last_month=summarize_period(conn, cars, f"{last_start:%B}", last_start, this_start, hours),
        daily=daily_charging(hours, today - timedelta(days=TREND_DAYS - 1), today, [c.key for c in cars]),
        full_range={c.key: read_full_range(conn, c, now - timedelta(days=HEALTH_DAYS), now) for c in cars},
        parked={c.key: read_parked_stretches(conn, c, last_complete_night(now), DRAIN_NIGHTS, now) for c in cars},
        efficiency={
            c.key: [w for start, end in weeks if (w := read_week_efficiency(conn, c, start, end, hours))]
            for c in cars
        },
        first_metered=None if first_metered is None else datetime.fromtimestamp(first_metered.hour_ts, LOCAL_TZ),
    )
