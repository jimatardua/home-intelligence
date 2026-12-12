"""Fixtures for the Cars page tests: the Utilities page's minimal fake HA
recorder (states + statistics tables, checked against domus's database),
plus helpers for writing the Tesla and Wall Connector entities."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest

from cars_dashboard.fleet import FLEET_CARS, FleetCar
from utilities_dashboard.tests.conftest import TZ, FakeRecorder, create_schema, local

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=TZ)
JIM, IRINA = FLEET_CARS

__all__ = ["IRINA", "JIM", "NOW", "TZ", "local", "parked_car", "write_counter"]


@pytest.fixture
def recorder():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    yield FakeRecorder(conn)
    conn.close()


def parked_car(rec: FakeRecorder, car: FleetCar, at: datetime, **overrides: str) -> None:
    """A car at home, locked and closed, unplugged and asleep, as of `at`."""
    states = {
        ("device_tracker", "location"): "Carport",
        ("lock", "lock"): "locked",
        ("cover", "windows"): "closed",
        ("cover", "frunk"): "closed",
        ("cover", "trunk"): "closed",
        ("sensor", "charging"): "disconnected",
        ("binary_sensor", "status"): "off",
        **{("binary_sensor", d): "off" for d in ("front_driver_door", "front_passenger_door",
                                                 "rear_driver_door", "rear_passenger_door")},
    }
    for key, value in overrides.items():
        domain, name = key.split("__")
        states[(domain, name)] = value
    for (domain, name), value in states.items():
        rec.state(car.entity(domain, name), value, at)


def write_counter(rec: FakeRecorder, car: FleetCar, start: datetime, values: list[float], every_min: int = 10) -> None:
    """charge_energy_added readings every `every_min` minutes from `start`."""
    for i, v in enumerate(values):
        rec.state(car.entity("sensor", "charge_energy_added"), str(v), start + timedelta(minutes=every_min * i))
