"""Tests for ev_alerts.py -- reading HA's EV alert sensors for the strip.

Same minimal in-memory recorder schema as the other home_dashboard tests,
plus state_attributes for the stalled sensor's reason/car.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from home_dashboard.ev_alerts import (
    LIMIT_LOW_HOLD,
    STALLED_ENTITY,
    STALLED_HOLD,
    get_ev_alerts,
    limit_low_entity,
    stalled_text,
)
from tire_rotation.rotations import SEVERITY_CAUTION, SEVERITY_WARN

TZ = ZoneInfo("America/Denver")
NOW = datetime(2026, 12, 19, 14, 0, tzinfo=TZ)


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    connection.execute(
        "CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL, attributes_id INTEGER)"
    )
    connection.execute("CREATE TABLE state_attributes (attributes_id INTEGER PRIMARY KEY, shared_attrs TEXT)")
    yield connection
    connection.close()


class Recorder:
    def __init__(self, conn):
        self.conn = conn
        self.ids: dict[str, int] = {}

    def add(self, entity_id: str, state: str, ago: timedelta, attrs: dict | None = None) -> None:
        if entity_id not in self.ids:
            self.ids[entity_id] = len(self.ids) + 1
            self.conn.execute("INSERT INTO states_meta VALUES (?, ?)", (self.ids[entity_id], entity_id))
        attributes_id = None
        if attrs is not None:
            attributes_id = self.conn.execute(
                "INSERT INTO state_attributes (shared_attrs) VALUES (?)", (json.dumps(attrs),)
            ).lastrowid
        self.conn.execute(
            "INSERT INTO states VALUES (?, ?, ?, ?)",
            (self.ids[entity_id], state, (NOW - ago).timestamp(), attributes_id),
        )


@pytest.fixture
def rec(conn):
    return Recorder(conn)


def _stalled(rec, ago, reason="below_limit", car="jim_s_tesla", state="on"):
    rec.add(STALLED_ENTITY, state, ago, {"reason": reason, "car": car})


# --- the stalled sensor -----------------------------------------------------


def test_nothing_recorded_means_no_alerts(conn):
    assert get_ev_alerts(conn, NOW) == []


def test_the_19_dec_stall_shows_once_held_for_the_hold(rec):
    _stalled(rec, timedelta(hours=1), state="off", reason="", car="")
    _stalled(rec, STALLED_HOLD)

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_WARN, "Jim's Tesla plugged in but not charging")]


def test_a_stall_not_yet_held_long_enough_is_not_shown(rec):
    """A car takes a minute or two to start drawing power after plug-in."""
    _stalled(rec, STALLED_HOLD - timedelta(minutes=1))

    assert get_ev_alerts(rec.conn, NOW) == []


def test_the_hold_counts_from_the_state_change_not_the_latest_reason(rec):
    _stalled(rec, timedelta(minutes=45), reason="never_started", car="")
    _stalled(rec, timedelta(minutes=2), reason="below_limit", car="irina_s_tesla")

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_WARN, "Irina's Tesla plugged in but not charging")]


def test_off_or_unavailable_means_no_stall_alert(rec):
    _stalled(rec, timedelta(hours=2))
    rec.add(STALLED_ENTITY, "unavailable", timedelta(minutes=30))

    assert get_ev_alerts(rec.conn, NOW) == []


def test_a_restart_restarts_the_hold(rec):
    _stalled(rec, timedelta(hours=2))
    rec.add(STALLED_ENTITY, "unavailable", timedelta(minutes=10, seconds=30))
    _stalled(rec, timedelta(minutes=10))

    assert get_ev_alerts(rec.conn, NOW) == []


def test_a_stalled_row_with_no_attributes_still_alerts_generically(rec):
    rec.add(STALLED_ENTITY, "on", timedelta(hours=1))

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_WARN, "Car plugged in but not charging")]


@pytest.mark.parametrize(
    "reason, car, text",
    [
        ("below_limit", "Jim's Tesla", "Jim's Tesla plugged in but not charging"),
        ("never_started", "Irina's Tesla", "Irina's Tesla plugged in but not charging"),
        ("never_started", None, "Car plugged in but not charging"),
        ("charger_negotiating", None, "Wall Connector stuck negotiating: cycle its breaker"),
        ("charger_error", "Jim's Tesla", "Wall Connector reports an error"),
        ("something_new", None, "Car plugged in but not charging"),
    ],
)
def test_stalled_text(reason, car, text):
    assert stalled_text(reason, car) == text


def test_an_unrecognised_car_key_falls_back_to_car(rec):
    _stalled(rec, timedelta(hours=1), car="someone_elses_tesla")

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_WARN, "Car plugged in but not charging")]


# --- the charge-limit sensors ----------------------------------------------


def test_the_15_dec_limit_shows_with_the_limit(rec):
    rec.add("number.irina_s_tesla_charge_limit", "50", timedelta(hours=2))
    rec.add(limit_low_entity("irina_s_tesla"), "on", LIMIT_LOW_HOLD)

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_CAUTION, "Irina's Tesla charge limit 50% (usually 80%)")]


def test_a_low_limit_not_yet_held_long_enough_is_not_shown(rec):
    rec.add("number.irina_s_tesla_charge_limit", "50", timedelta(hours=2))
    rec.add(limit_low_entity("irina_s_tesla"), "on", LIMIT_LOW_HOLD - timedelta(minutes=1))

    assert get_ev_alerts(rec.conn, NOW) == []


def test_the_limit_is_the_last_known_one_while_fleet_is_unknown(rec):
    rec.add("number.irina_s_tesla_charge_limit", "50", timedelta(hours=2))
    rec.add("number.irina_s_tesla_charge_limit", "unknown", timedelta(hours=1))
    rec.add(limit_low_entity("irina_s_tesla"), "on", timedelta(hours=2))

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_CAUTION, "Irina's Tesla charge limit 50% (usually 80%)")]


def test_no_limit_reading_at_all_says_set_low(rec):
    rec.add(limit_low_entity("jim_s_tesla"), "on", timedelta(hours=1))

    assert get_ev_alerts(rec.conn, NOW) == [(SEVERITY_CAUTION, "Jim's Tesla charge limit set low (usually 80%)")]


def test_limit_off_means_no_alert(rec):
    rec.add(limit_low_entity("jim_s_tesla"), "off", timedelta(hours=1))

    assert get_ev_alerts(rec.conn, NOW) == []


def test_stall_first_then_both_cars_limits_in_car_order(rec):
    rec.add(limit_low_entity("irina_s_tesla"), "on", timedelta(hours=1))
    rec.add(limit_low_entity("jim_s_tesla"), "on", timedelta(hours=1))
    rec.add("number.jim_s_tesla_charge_limit", "60", timedelta(hours=1))
    rec.add("number.irina_s_tesla_charge_limit", "50", timedelta(hours=1))
    _stalled(rec, timedelta(hours=1), reason="charger_negotiating", car="")

    assert get_ev_alerts(rec.conn, NOW) == [
        (SEVERITY_WARN, "Wall Connector stuck negotiating: cycle its breaker"),
        (SEVERITY_CAUTION, "Jim's Tesla charge limit 60% (usually 80%)"),
        (SEVERITY_CAUTION, "Irina's Tesla charge limit 50% (usually 80%)"),
    ]


# That STALLED_HOLD/LIMIT_LOW_HOLD match the notifying automations' `for:`
# is checked in ha_config/tests/test_ev_charging.py, which loads the package.
