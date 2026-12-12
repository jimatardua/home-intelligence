"""Both Teslas as Home Assistant's Tesla Fleet integration records them, and
each car's status right now.

Tesla Fleet only updates while a car is awake (roughly every 10 minutes),
HA writes a row only when a value changes, and every integration reload
writes "unknown" for every entity. So everything here reads the last
*real* state (get_last_known_state / get_last_numeric_reading), never the
latest row: a car asleep in the carport keeps its last values, which are
still true because it isn't doing anything.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from energy_report.ha_recorder import (
    KnownState,
    get_last_known_state,
    get_last_numeric_reading,
    has_real_state_at,
)
from tire_rotation.rotations import CARS, Car, CarRotationStatus


@dataclass(frozen=True)
class FleetCar:
    car: Car  # key and label, shared with tire_rotation
    prefix: str  # Tesla Fleet's object-id prefix, e.g. "jim_s_tesla"
    # The car's chart color on the light and dark themes: categorical slots
    # 1 and 3 (blue, aqua), checked with the dataviz palette validator
    # against both card surfaces, all pairs. Not the cars' paint: red is
    # the pages' warning color.
    color_light: str
    color_dark: str

    @property
    def key(self) -> str:
        return self.car.key

    @property
    def label(self) -> str:
        return self.car.label

    @property
    def css_var(self) -> str:
        return f"--car-{self.key}"

    def entity(self, domain: str, name: str) -> str:
        return f"{domain}.{self.prefix}_{name}"


FLEET_CARS: tuple[FleetCar, ...] = (
    FleetCar(CARS["jim"], "jim_s_tesla", "#257de0", "#338ced"),
    FleetCar(CARS["irina"], "irina_s_tesla", "#00b894", "#00a888"),
)

HOME_ZONE = "Carport"

# Tesla Fleet's `charging` sensor states, as the page words them.
CHARGING_WORDS = {
    "charging": "Charging",
    "starting": "Starting to charge",
    "complete": "Charge complete",
    "stopped": "Plugged in, stopped",
    "no_power": "Plugged in, no power",
    "disconnected": "Unplugged",
}
CHARGING_NOW = frozenset({"charging", "starting"})

DOORS = ("front_driver_door", "front_passenger_door", "rear_driver_door", "rear_passenger_door")

# Tesla Fleet's frunk and trunk covers report "open" whenever they have no
# value at all, which is the case right after every integration reload
# while the car is asleep (seen on domus 2026-12-10..12: every phantom
# "open" landed in a reload burst in which the lock, doors and windows all
# went "unknown"). Such an "open" only counts if the car's lock had a real
# state in the same burst. The burst's rows land within a second or two
# of each other, in no fixed order, hence the window.
RELOAD_BURST = timedelta(seconds=2)


@dataclass(frozen=True)
class CarStatus:
    car: FleetCar
    battery_pct: float | None
    range_mi: float | None
    charge_limit_pct: float | None
    charging: str | None  # raw Fleet state, a CHARGING_WORDS key (or something new)
    charger_kw: float | None  # only while charging
    session_kwh: float | None  # only while charging
    location: str | None  # HOME_ZONE, "not_home", or another zone's name
    open_items: tuple[str, ...]  # e.g. ("Unlocked", "Frunk open"); empty = all closed
    unknown_items: tuple[str, ...]  # checks with no state recorded at all
    awake: KnownState | None  # binary_sensor.<car>_status: "on" awake / "off" asleep
    odometer_mi: float | None
    tires: CarRotationStatus | None


def _known(conn: sqlite3.Connection, entity_id: str) -> str | None:
    known = get_last_known_state(conn, entity_id)
    return known.state if known else None


def _number(conn: sqlite3.Connection, entity_id: str, now: datetime) -> float | None:
    return get_last_numeric_reading(conn, entity_id, now).value


def last_real_hatch_state(conn: sqlite3.Connection, car: FleetCar, name: str) -> str | None:
    """The frunk's or trunk's (`name`) last real state, skipping any "open"
    Tesla Fleet wrote while it had no data from the car (see RELOAD_BURST).
    None when there's no real state at all."""
    cover = car.entity("cover", name)
    lock = car.entity("lock", "lock")
    known = get_last_known_state(conn, cover)
    while known is not None:
        if known.state == "closed" or has_real_state_at(conn, lock, known.at_local + RELOAD_BURST):
            return known.state
        known = get_last_known_state(conn, cover, known.at_local - timedelta(microseconds=1))
    return None


def closure_checks(conn: sqlite3.Connection, car: FleetCar) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(what's open or unlocked, which checks have no state at all).

    Doors are one item ("Door open") however many are open; windows come
    from the car's own all-windows cover; the frunk and trunk skip Tesla
    Fleet's phantom "open" (last_real_hatch_state). The charge port door
    isn't checked: it's open whenever the car is plugged in, which is normal.
    """
    open_items: list[str] = []
    unknown: list[str] = []

    def check(label_open: str, state: str | None, closed_state: str) -> None:
        if state is None:
            unknown.append(label_open)
        elif state != closed_state:
            open_items.append(label_open)

    check("Unlocked", _known(conn, car.entity("lock", "lock")), "locked")
    door_states = [_known(conn, car.entity("binary_sensor", d)) for d in DOORS]
    if all(s is None for s in door_states):
        unknown.append("Door open")
    elif any(s == "on" for s in door_states):
        open_items.append("Door open")
    check("Windows open", _known(conn, car.entity("cover", "windows")), "closed")
    check("Frunk open", last_real_hatch_state(conn, car, "frunk"), "closed")
    check("Trunk open", last_real_hatch_state(conn, car, "trunk"), "closed")
    return tuple(open_items), tuple(unknown)


def read_car_status(
    conn: sqlite3.Connection, car: FleetCar, now: datetime, tires: CarRotationStatus | None
) -> CarStatus:
    charging = _known(conn, car.entity("sensor", "charging"))
    is_charging = charging in CHARGING_NOW
    open_items, unknown_items = closure_checks(conn, car)
    return CarStatus(
        car=car,
        battery_pct=_number(conn, car.entity("sensor", "battery_level"), now),
        range_mi=_number(conn, car.entity("sensor", "battery_range"), now),
        charge_limit_pct=_number(conn, car.entity("number", "charge_limit"), now),
        charging=charging,
        charger_kw=_number(conn, car.entity("sensor", "charger_power"), now) if is_charging else None,
        session_kwh=_number(conn, car.entity("sensor", "charge_energy_added"), now) if is_charging else None,
        location=_known(conn, car.entity("device_tracker", "location")),
        open_items=open_items,
        unknown_items=unknown_items,
        awake=get_last_known_state(conn, car.entity("binary_sensor", "status")),
        odometer_mi=_number(conn, car.car.odometer_entity, now),
        tires=tires,
    )
