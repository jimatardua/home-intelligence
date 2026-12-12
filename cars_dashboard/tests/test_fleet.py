"""Tests for fleet.py: the cars' entities and their status right now."""

from __future__ import annotations

from cars_dashboard.fleet import FLEET_CARS, closure_checks, read_car_status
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
