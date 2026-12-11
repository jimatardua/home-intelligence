"""Tests for generate_dashboard.get_batteries -- which sensors the battery
strip shows, in what order, read from a minimal fake recorder DB."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from home_dashboard.generate_dashboard import OUTDOOR_BATTERY_ENTITY, get_batteries, get_tire_alert
from tire_rotation.rotations import CARS, SEVERITY_CAUTION, SEVERITY_WARN, log_error_alert

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone(timedelta(hours=-7)))


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    connection.execute(
        "CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL, attributes_id INTEGER)"
    )
    yield connection
    connection.close()


def _add(connection, metadata_id: int, entity_id: str, state: str, minutes_ago: float = 1) -> None:
    connection.execute("INSERT OR IGNORE INTO states_meta VALUES (?, ?)", (metadata_id, entity_id))
    connection.execute(
        "INSERT INTO states (metadata_id, state, last_updated_ts) VALUES (?, ?, ?)",
        (metadata_id, state, (NOW - timedelta(minutes=minutes_ago)).timestamp()),
    )


def test_get_batteries_outdoor_first_then_the_three_govee_sensors(conn):
    _add(conn, 1, OUTDOOR_BATTERY_ENTITY, "100")
    _add(conn, 2, "sensor.wineador_th01_battery", "83")
    _add(conn, 3, "sensor.drybox_th02_battery", "17")
    _add(conn, 4, "sensor.desk_th03_battery", "77")

    batteries = get_batteries(conn, NOW)

    assert [(b.label, b.pct, b.status) for b in batteries] == [
        ("Outdoor", 100.0, "ok"),
        ("Wineador", 83.0, "ok"),
        ("Drybox", 17.0, "low"),
        ("Desk", 77.0, "ok"),
    ]


def test_get_batteries_on_an_empty_recorder_reports_all_four_as_not_reporting(conn):
    batteries = get_batteries(conn, NOW)

    assert [b.label for b in batteries] == ["Outdoor", "Wineador", "Drybox", "Desk"]
    assert {b.status for b in batteries} == {"not_reporting"}
    assert all(b.pct is None for b in batteries)


def test_get_batteries_dead_govee_sensor_does_not_affect_the_others(conn):
    _add(conn, 1, OUTDOOR_BATTERY_ENTITY, "100")
    _add(conn, 2, "sensor.wineador_th01_battery", "83")
    _add(conn, 3, "sensor.drybox_th02_battery", "4", minutes_ago=120)
    _add(conn, 3, "sensor.drybox_th02_battery", "unavailable", minutes_ago=115)
    _add(conn, 4, "sensor.desk_th03_battery", "77")

    statuses = {b.label: b.status for b in get_batteries(conn, NOW)}

    assert statuses == {"Outdoor": "ok", "Wineador": "ok", "Drybox": "not_reporting", "Desk": "ok"}


# --- get_tire_alert -----------------------------------------------------------


def test_tire_alert_with_no_log_asks_for_both_cars_to_be_logged(conn, tmp_path):
    severity, text = get_tire_alert(conn, tmp_path / "missing.json", NOW)

    assert severity == SEVERITY_CAUTION
    assert "Jim's Tesla" in text and "Irina's Tesla" in text


def test_tire_alert_reads_the_log_and_odometers(conn, tmp_path):
    log = tmp_path / "log.json"
    log.write_text(
        '{"rotations": ['
        '{"car": "jim", "date": "2026-11-01", "odometer_mi": 30000},'
        '{"car": "irina", "date": "2026-11-01", "odometer_mi": 20000}]}'
    )
    _add(conn, 1, CARS["jim"].odometer_entity, "36300")  # 50 mi overdue
    _add(conn, 2, CARS["irina"].odometer_entity, "21000")  # fine

    assert get_tire_alert(conn, log, NOW) == (SEVERITY_WARN, "Rotate tires: Jim's Tesla 50 mi overdue")


def test_tire_alert_on_a_damaged_log_is_a_visible_warning_not_a_crash(conn, tmp_path, capsys):
    log = tmp_path / "log.json"
    log.write_text("{oops")

    assert get_tire_alert(conn, log, NOW) == log_error_alert()
    assert "tire rotation log" in capsys.readouterr().err
