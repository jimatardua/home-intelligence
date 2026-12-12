"""Tests for fleet.py: the cars' entities and their status right now."""

from __future__ import annotations

from datetime import timedelta

import pytest

from cars_dashboard.fleet import FLEET_CARS, closure_checks, last_real_hatch_state, read_car_status
from tire_rotation.rotations import CARS

from .conftest import IRINA, JIM, NOW, local, parked_car


def test_fleet_cars_match_the_tire_rotation_cars():
    assert [c.key for c in FLEET_CARS] == list(CARS)
    for car in FLEET_CARS:
        assert car.entity("sensor", "odometer") == car.car.odometer_entity
        assert car.label == CARS[car.key].label


def test_entity_names_follow_tesla_fleet():
    assert JIM.entity("binary_sensor", "front_driver_door") == "binary_sensor.jim_s_tesla_front_driver_door"
    assert IRINA.entity("number", "charge_limit") == "number.irina_s_tesla_charge_limit"
    assert JIM.css_var == "--car-jim"


def test_closure_checks_all_closed(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    assert closure_checks(recorder.conn, JIM) == ((), ())


def test_closure_checks_names_what_is_open(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9), lock__lock="unlocked", cover__frunk="open",
               binary_sensor__rear_passenger_door="on", cover__windows="open")
    open_items, unknown = closure_checks(recorder.conn, JIM)
    assert open_items == ("Unlocked", "Door open", "Windows open", "Frunk open")
    assert unknown == ()


def test_closure_checks_ride_out_a_reload(recorder):
    # A Tesla Fleet reload writes "unknown" for everything; the car is
    # still as it was.
    parked_car(recorder, JIM, local(2026, 12, 11, 9), lock__lock="unlocked")
    parked_car(recorder, JIM, local(2026, 12, 11, 10), **{k: "unknown" for k in (
        "lock__lock", "cover__windows", "cover__frunk", "cover__trunk")})
    assert closure_checks(recorder.conn, JIM)[0] == ("Unlocked",)


def _reload_while_asleep(recorder, car, at, lock_offset_s=0.0):
    """What Tesla Fleet writes when it reloads while the car is asleep
    (domus, 2026-12-12 07:56): everything "unavailable", then, a couple of
    seconds later, the lock and windows "unknown" but the frunk and trunk
    "open". `lock_offset_s` shifts the lock's row within the burst."""
    for name in ("lock__lock", "cover__windows", "cover__frunk", "cover__trunk"):
        domain, entity = name.split("__")
        recorder.state(car.entity(domain, entity), "unavailable", at)
    burst = at + timedelta(seconds=2)
    recorder.state(car.entity("lock", "lock"), "unknown", burst + timedelta(seconds=lock_offset_s))
    recorder.state(car.entity("cover", "windows"), "unknown", burst)
    recorder.state(car.entity("cover", "frunk"), "open", burst)
    recorder.state(car.entity("cover", "trunk"), "open", burst)


@pytest.mark.parametrize("lock_offset_s", [-1.0, 0.0, 1.0])
def test_closure_checks_ignore_the_phantom_open_after_a_reload(recorder, lock_offset_s):
    # The lock's "unknown" may land a second before or after the covers'.
    parked_car(recorder, JIM, local(2026, 12, 12, 6))
    _reload_while_asleep(recorder, JIM, local(2026, 12, 12, 7, 56), lock_offset_s)
    assert closure_checks(recorder.conn, JIM) == ((), ())
    assert last_real_hatch_state(recorder.conn, JIM, "frunk") == "closed"


def test_closure_checks_ignore_repeated_phantoms(recorder):
    parked_car(recorder, IRINA, local(2026, 12, 11, 9))
    for hour in (10, 14, 22):
        _reload_while_asleep(recorder, IRINA, local(2026, 12, 11, hour))
    assert closure_checks(recorder.conn, IRINA) == ((), ())


def test_closure_checks_keep_a_real_open_through_a_phantom(recorder):
    # Really open while awake (lock known in the same burst), then a reload.
    parked_car(recorder, JIM, local(2026, 12, 11, 9), cover__trunk="open")
    _reload_while_asleep(recorder, JIM, local(2026, 12, 11, 10))
    assert closure_checks(recorder.conn, JIM)[0] == ("Trunk open",)


def test_closure_checks_believe_a_real_open(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    _reload_while_asleep(recorder, JIM, local(2026, 12, 11, 10))
    # The car wakes: lock known again, frunk really opened.
    parked_car(recorder, JIM, local(2026, 12, 11, 11), binary_sensor__status="on", cover__frunk="open")
    assert closure_checks(recorder.conn, JIM)[0] == ("Frunk open",)


def test_closure_checks_phantom_only_is_unknown_not_open(recorder):
    # A cover whose only "real" state is a phantom has no state we trust.
    _reload_while_asleep(recorder, JIM, local(2026, 12, 11, 10))
    open_items, unknown = closure_checks(recorder.conn, JIM)
    assert "Frunk open" not in open_items and "Trunk open" not in open_items
    assert {"Frunk open", "Trunk open"} <= set(unknown)
    assert last_real_hatch_state(recorder.conn, JIM, "trunk") is None


def test_closure_checks_report_never_recorded_checks(recorder):
    recorder.state(JIM.entity("lock", "lock"), "locked", local(2026, 12, 11, 9))
    open_items, unknown = closure_checks(recorder.conn, JIM)
    assert open_items == ()
    assert unknown == ("Door open", "Windows open", "Frunk open", "Trunk open")


def test_read_car_status_parked(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    recorder.state(JIM.entity("sensor", "battery_level"), "66", local(2026, 12, 11, 9))
    recorder.state(JIM.entity("sensor", "battery_range"), "207.01", local(2026, 12, 11, 9))
    recorder.state(JIM.entity("number", "charge_limit"), "80", local(2026, 12, 11, 9))
    recorder.state(JIM.entity("sensor", "charger_power"), "7", local(2026, 12, 10, 20))  # stale, from a past charge
    recorder.state(JIM.car.odometer_entity, "7331.85", local(2026, 12, 11, 9))

    s = read_car_status(recorder.conn, JIM, NOW, None)
    assert (s.battery_pct, s.range_mi, s.charge_limit_pct) == (66.0, 207.01, 80.0)
    assert s.charging == "disconnected"
    assert s.charger_kw is None  # only shown while charging
    assert s.location == "Carport"
    assert s.awake is not None and s.awake.state == "off"
    assert s.odometer_mi == 7331.85


def test_read_car_status_charging(recorder):
    parked_car(recorder, IRINA, local(2026, 12, 11, 9), sensor__charging="charging", binary_sensor__status="on")
    recorder.state(IRINA.entity("sensor", "charger_power"), "7", local(2026, 12, 11, 13))
    recorder.state(IRINA.entity("sensor", "charge_energy_added"), "11.12", local(2026, 12, 11, 14))
    s = read_car_status(recorder.conn, IRINA, NOW, None)
    assert s.charger_kw == 7.0
    assert s.session_kwh == 11.12


def test_read_car_status_with_nothing_recorded(recorder):
    s = read_car_status(recorder.conn, JIM, NOW, None)
    assert s.battery_pct is None and s.charging is None and s.location is None and s.awake is None
    assert s.open_items == ()
    assert "Unlocked" in s.unknown_items
