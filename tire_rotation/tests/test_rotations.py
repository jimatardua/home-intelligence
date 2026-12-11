"""Tests for tire_rotation.rotations: the log file, the per-car decision,
and the strip message."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from tire_rotation.rotations import (
    CARS,
    DUE_SOON_MI,
    ROTATION_INTERVAL_MI,
    SEVERITY_CAUTION,
    SEVERITY_WARN,
    STATUS_DUE_SOON,
    STATUS_LOG_MISMATCH,
    STATUS_NO_ODOMETER,
    STATUS_NOT_LOGGED,
    STATUS_OK,
    STATUS_OVERDUE,
    CarRotationStatus,
    Rotation,
    RotationLogError,
    classify,
    latest_rotation,
    load_rotations,
    log_error_alert,
    read_statuses,
    save_rotations,
    tire_alert_message,
)

from .conftest import NOW

JIM = CARS["jim"]
IRINA = CARS["irina"]


def _rot(car="irina", on=date(2026, 12, 11), odo=33161.5, note=""):
    return Rotation(car=car, on=on, odometer_mi=odo, note=note)


# --- log file ---------------------------------------------------------------


def test_missing_log_is_an_empty_log(tmp_path):
    assert load_rotations(tmp_path / "nope.json") == []


def test_save_then_load_round_trips_sorted_by_car_then_date(tmp_path):
    path = tmp_path / "data" / "log.json"  # parent dir created on save
    rotations = [
        _rot("jim", date(2026, 12, 10), 41000.0, "at home"),
        _rot("irina", date(2026, 12, 11), 33161.5),
        _rot("irina", date(2026, 6, 1), 27000),
    ]
    save_rotations(path, rotations)

    loaded = load_rotations(path)

    assert [(r.car, r.on) for r in loaded] == [
        ("irina", date(2026, 6, 1)),
        ("irina", date(2026, 12, 11)),
        ("jim", date(2026, 12, 10)),
    ]
    assert loaded[2].note == "at home"
    assert "note" not in json.loads(path.read_text())["rotations"][0]  # empty notes aren't written


@pytest.mark.parametrize(
    "content, message",
    [
        ("{not json", "can't read"),
        ("[]", "expected"),
        ('{"rotations": {}}', "expected"),
        ('{"rotations": [1]}', "not an object"),
        ('{"rotations": [{"car": "bob", "date": "2026-12-11", "odometer_mi": 1}]}', "unknown car"),
        ('{"rotations": [{"car": "jim", "odometer_mi": 1}]}', "date"),
        ('{"rotations": [{"car": "jim", "date": "12/11/2026", "odometer_mi": 1}]}', "date"),
        ('{"rotations": [{"car": "jim", "date": "2026-12-11"}]}', "odometer_mi"),
        ('{"rotations": [{"car": "jim", "date": "2026-12-11", "odometer_mi": "41000"}]}', "odometer_mi"),
        ('{"rotations": [{"car": "jim", "date": "2026-12-11", "odometer_mi": true}]}', "odometer_mi"),
        ('{"rotations": [{"car": "jim", "date": "2026-12-11", "odometer_mi": -5}]}', "odometer_mi"),
        ('{"rotations": [{"car": "jim", "date": "2026-12-11", "odometer_mi": 5, "note": 3}]}', "note"),
    ],
)
def test_a_damaged_log_raises_instead_of_reading_as_empty(tmp_path, content, message):
    path = tmp_path / "log.json"
    path.write_text(content)

    with pytest.raises(RotationLogError, match=message):
        load_rotations(path)


def test_latest_rotation_is_by_date_not_file_order():
    rotations = [_rot(on=date(2026, 12, 11), odo=33161), _rot(on=date(2026, 6, 1), odo=27000), _rot("jim")]

    assert latest_rotation(rotations, "irina").odometer_mi == 33161
    assert latest_rotation(rotations, "nobody") is None


# --- classify ---------------------------------------------------------------


def test_classify_thresholds():
    last = _rot(odo=10000)
    due_soon_edge = 10000 + ROTATION_INTERVAL_MI - DUE_SOON_MI

    assert classify("X", last, 10000).status == STATUS_OK
    assert classify("X", last, due_soon_edge - 1).status == STATUS_OK
    assert classify("X", last, due_soon_edge).status == STATUS_DUE_SOON
    assert classify("X", last, 10000 + ROTATION_INTERVAL_MI - 1).status == STATUS_DUE_SOON
    assert classify("X", last, 10000 + ROTATION_INTERVAL_MI).status == STATUS_OVERDUE


def test_classify_reports_miles_since_and_remaining():
    s = classify("X", _rot(odo=10000), 15900)

    assert s == CarRotationStatus("X", STATUS_DUE_SOON, miles_since=5900, miles_remaining=350)


def test_classify_without_a_logged_rotation_or_odometer():
    assert classify("X", None, 12345).status == STATUS_NOT_LOGGED
    assert classify("X", None, None).status == STATUS_NOT_LOGGED  # logging is still the thing to do
    assert classify("X", _rot(), None).status == STATUS_NO_ODOMETER


def test_classify_odometer_below_the_log_is_a_mismatch_not_negative_miles():
    s = classify("X", _rot(odo=33161), 3316)

    assert s.status == STATUS_LOG_MISMATCH
    assert s.miles_remaining is None


# --- read_statuses (recorder) ----------------------------------------------


def test_read_statuses_uses_the_last_real_odometer_through_a_fleet_reload(recorder):
    recorder.add(IRINA.odometer_entity, "39000.0", NOW - timedelta(hours=3))
    recorder.add(IRINA.odometer_entity, "unknown", NOW - timedelta(hours=1))  # Fleet reload
    rotations = [_rot("irina", odo=33000.0), _rot("jim", odo=41000.0)]

    statuses = read_statuses(recorder.conn, rotations, NOW)

    assert [s.label for s in statuses] == [JIM.label, IRINA.label]  # CARS order
    assert statuses[0].status == STATUS_NO_ODOMETER  # jim: never reported
    assert statuses[1].status == STATUS_DUE_SOON
    assert statuses[1].miles_remaining == 250


# --- tire_alert_message -----------------------------------------------------


def _s(label, status, remaining=None):
    return CarRotationStatus(label, status, miles_remaining=remaining)


def test_no_message_when_every_car_is_fine_or_unknown():
    assert tire_alert_message([_s("A", STATUS_OK, 4000), _s("B", STATUS_NO_ODOMETER)]) is None
    assert tire_alert_message([]) is None


def test_due_soon_message():
    assert tire_alert_message([_s("Irina's Tesla", STATUS_DUE_SOON, 420.4)]) == (
        SEVERITY_CAUTION,
        "Rotate tires: Irina's Tesla in 420 mi",
    )


def test_overdue_message_with_thousands_separator():
    assert tire_alert_message([_s("Jim's Tesla", STATUS_OVERDUE, -1250)]) == (
        SEVERITY_WARN,
        "Rotate tires: Jim's Tesla 1,250 mi overdue",
    )


def test_not_logged_message():
    assert tire_alert_message([_s("Jim's Tesla", STATUS_NOT_LOGGED)]) == (
        SEVERITY_CAUTION,
        "Log tire rotation: Jim's Tesla",
    )


def test_cars_with_nothing_logged_share_one_clause_after_the_urgent_ones():
    severity, text = tire_alert_message(
        [_s("Jim's Tesla", STATUS_NOT_LOGGED), _s("Irina's Tesla", STATUS_NOT_LOGGED)]
    )
    assert (severity, text) == (SEVERITY_CAUTION, "Log tire rotation: Jim's Tesla, Irina's Tesla")

    severity, text = tire_alert_message([_s("Jim's Tesla", STATUS_NOT_LOGGED), _s("Irina's Tesla", STATUS_OVERDUE, -5)])
    assert (severity, text) == (SEVERITY_WARN, "Rotate tires: Irina's Tesla 5 mi overdue · Log tire rotation: Jim's Tesla")


def test_the_longest_realistic_message_fits_the_strip():
    _, text = tire_alert_message(
        [_s("Irina's Tesla", STATUS_OVERDUE, -12_345), _s("Jim's Tesla", STATUS_DUE_SOON, 499)]
    )
    assert len(text) <= 80


def test_worst_car_first_and_worst_severity_wins():
    severity, text = tire_alert_message(
        [_s("Jim's Tesla", STATUS_DUE_SOON, 300), _s("Irina's Tesla", STATUS_OVERDUE, -10)]
    )

    assert severity == SEVERITY_WARN
    assert text == "Rotate tires: Irina's Tesla 10 mi overdue · Jim's Tesla in 300 mi"


def test_log_mismatch_is_a_warning():
    severity, text = tire_alert_message([_s("Jim's Tesla", STATUS_LOG_MISMATCH)])

    assert severity == SEVERITY_WARN
    assert text == "Check tire log: Jim's Tesla odometer below it"


def test_log_error_alert_is_a_warning():
    assert log_error_alert() == (SEVERITY_WARN, "Tire rotation log unreadable")
