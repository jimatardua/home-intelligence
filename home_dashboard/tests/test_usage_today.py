"""Tests for usage_today.py -- live "since midnight" A/C + EV estimate.

Uses the Utilities page's minimal recorder schema (states and statistics):
EV energy comes from cars_dashboard.charging, which reads the cars'
charge_energy_added counters and the Wall Connector's hourly statistics.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from cars_dashboard.charging import ASSUMED_CHARGING_EFFICIENCY, WALL_ENERGY
from energy_report.disaggregation import AC_ESTIMATED_KW
from home_dashboard.usage_today import AC_ENTITY, get_usage_today
from utilities_dashboard.tests.conftest import FakeRecorder, create_schema

JIM_COUNTER = "sensor.jim_s_tesla_charge_energy_added"
IRINA_COUNTER = "sensor.irina_s_tesla_charge_energy_added"
JIM_POWER = "sensor.jim_s_tesla_charger_power"

TZ = ZoneInfo("America/Denver")


def _dt(h, m=0) -> datetime:
    return datetime(2026, 7, 21, h, m, tzinfo=TZ)


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    yield connection
    connection.close()


def _add_entity(connection, metadata_id: int, entity_id: str) -> None:
    connection.execute("INSERT INTO states_meta VALUES (?, ?)", (metadata_id, entity_id))


def _add_state(connection, metadata_id: int, state: str, at_local: datetime) -> None:
    connection.execute(
        "INSERT INTO states (metadata_id, state, last_updated_ts) VALUES (?, ?, ?)",
        (metadata_id, state, at_local.timestamp()),
    )


def test_no_data_returns_zero_not_a_crash(conn):
    conn.commit()
    usage = get_usage_today(conn, _dt(14, 30))
    assert usage.ac_kwh == 0.0
    assert usage.ev_kwh == 0.0 and isinstance(usage.ev_kwh, float)
    assert usage.as_of == _dt(14, 30)


def test_ac_full_hours_since_midnight(conn):
    _add_entity(conn, 1, AC_ENTITY)
    _add_state(conn, 1, "off", _dt(0, 0))
    _add_state(conn, 1, "on", _dt(10, 0))
    _add_state(conn, 1, "off", _dt(12, 0))
    conn.commit()

    usage = get_usage_today(conn, _dt(14, 0))
    assert usage.ac_kwh == pytest.approx(2 * AC_ESTIMATED_KW)


def test_ac_ongoing_partial_current_hour_clips_to_now(conn):
    # AC turns on at 14:00 and is still running -- "now" is 14:30, so only
    # a half hour should count, not the full hour.
    _add_entity(conn, 1, AC_ENTITY)
    _add_state(conn, 1, "on", _dt(14, 0))
    conn.commit()

    usage = get_usage_today(conn, _dt(14, 30))
    assert usage.ac_kwh == pytest.approx(0.5 * AC_ESTIMATED_KW)


def _counter(rec: FakeRecorder, entity: str, start: datetime, values: list[float]) -> None:
    """charge_energy_added readings every 10 minutes, as Fleet polls a charging car."""
    for i, v in enumerate(values):
        rec.state(entity, str(v), start + timedelta(minutes=10 * i))


def test_ev_charging_since_midnight_from_the_counter(conn):
    rec = FakeRecorder(conn)
    _counter(rec, JIM_COUNTER, _dt(9, 0), [0.0, 1.0, 2.0, 3.0])
    usage = get_usage_today(conn, _dt(14, 0))
    # No Wall Connector reading: battery gain over the assumed efficiency.
    assert usage.ev_kwh == pytest.approx(round(3.0 / ASSUMED_CHARGING_EFFICIENCY, 2))


def test_ev_charging_prefers_the_wall_connector_meter(conn):
    rec = FakeRecorder(conn)
    _counter(rec, JIM_COUNTER, _dt(9, 0), [0.0, 1.0, 2.0, 3.0])
    rec.hourly(WALL_ENERGY, _dt(8), [(100.0, 100.0), (103.4, 103.4)])
    usage = get_usage_today(conn, _dt(14, 0))
    assert usage.ev_kwh == pytest.approx(3.4)


def test_ev_ignores_charger_power_held_while_the_car_sleeps(conn):
    # The bug this replaced: Fleet stops reporting when a car falls asleep
    # after a charge, HA holds the last charger_power, and integrating it
    # invented ~7 kW all day. The counter didn't move, so nothing charged.
    rec = FakeRecorder(conn)
    rec.state(JIM_POWER, "7.0", _dt(1, 0))
    rec.state(JIM_COUNTER, "12.5", _dt(1, 0))
    usage = get_usage_today(conn, _dt(14, 0))
    assert usage.ev_kwh == 0.0 and isinstance(usage.ev_kwh, float)


def test_ev_charging_before_midnight_does_not_count(conn):
    rec = FakeRecorder(conn)
    _counter(rec, JIM_COUNTER, _dt(0, 0) - timedelta(minutes=30), [0.0, 1.0, 2.0, 3.0, 4.0])
    usage = get_usage_today(conn, _dt(14, 0))
    # Only the 00:00-00:10 reading's kWh is today's.
    assert usage.ev_kwh == pytest.approx(round(1.0 / ASSUMED_CHARGING_EFFICIENCY, 2))


def test_both_cars_summed(conn):
    rec = FakeRecorder(conn)
    _counter(rec, JIM_COUNTER, _dt(9, 0), [0.0, 1.0, 2.0])
    _counter(rec, IRINA_COUNTER, _dt(9, 0), [0.0, 0.5, 1.0])
    usage = get_usage_today(conn, _dt(14, 0))
    assert usage.ev_kwh == pytest.approx(round(3.0 / ASSUMED_CHARGING_EFFICIENCY, 2))


def test_gap_state_does_not_crash_and_contributes_nothing(conn):
    _add_entity(conn, 1, AC_ENTITY)
    _add_state(conn, 1, "unavailable", _dt(10, 0))
    conn.commit()

    usage = get_usage_today(conn, _dt(14, 0))
    assert usage.ac_kwh == 0.0
