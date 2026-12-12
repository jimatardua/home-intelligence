"""A/C + EV usage estimate for "today so far."

RMP's own archive lags ~2 days, so it can never show "today" -- the only
genuinely live-observable usage signals in this whole project are A/C
runtime (nameplate-based estimate) and EV charging (the Wall Connector's
meter, or the cars' charge_energy_added counters before an hour's meter
reading exists), exactly what the TOU report and the Cars page use. This
reuses the same code, just queried live for "since local midnight".

Deliberately not "total house usage" -- there's no way to know that without
RMP's actual meter reading, which isn't available yet for today. Callers
must present this as what it is: an estimate of these two loads
specifically, not the whole house.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import sqlite3

from cars_dashboard.charging import charging_kwh_by_hour
from cars_dashboard.fleet import FLEET_CARS
from energy_report.disaggregation import ac_kwh_for_hour
from energy_report.ha_recorder import get_binary_sensor_intervals

AC_ENTITY = "binary_sensor.family_room_ac_running"


@dataclass(frozen=True)
class UsageToday:
    ac_kwh: float
    ev_kwh: float
    as_of: datetime


def get_usage_today(conn: sqlite3.Connection, now_local: datetime) -> UsageToday:
    """A/C + EV kWh from local midnight through `now_local`.

    Queries A/C intervals with `now_local` as the window's own end
    boundary, so an on-going run is clipped to "now" rather than projected
    into the future. Charging can't run ahead of now either: the cars'
    counters only place energy up to their latest reading, and HA compiles
    the Wall Connector's hourly statistics only once an hour has ended.
    """
    midnight = now_local.replace(hour=0, minute=0, second=0, microsecond=0)

    ac_intervals = get_binary_sensor_intervals(conn, AC_ENTITY, midnight, now_local)
    ev_kwh = sum(
        (sum(by_car.values()) for by_car in charging_kwh_by_hour(conn, FLEET_CARS, midnight, now_local).values()),
        0.0,
    )

    ac_kwh = 0.0
    hour_start = midnight
    while hour_start < now_local:
        ac_kwh += ac_kwh_for_hour(ac_intervals, hour_start)
        hour_start += timedelta(hours=1)

    return UsageToday(ac_kwh=round(ac_kwh, 2), ev_kwh=round(ev_kwh, 2), as_of=now_local)
