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
    RotationRefused,
    classify,
    latest_rotation,
    load_rotations,
    log_error_alert,
    log_rotation_now,
    read_statuses,
    record_rotation,
    save_rotations,
    tire_alert_message,
    tire_buttons,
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

    assert s == CarRotationStatus("X", STATUS_DUE_SOON, miles_since=5900, miles_remaining=350, odometer_mi=15900)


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
    assert [s.car for s in statuses] == ["jim", "irina"]
    assert statuses[1].odometer_mi == 39000.0


# --- tire_buttons ------------------------------------------------------------


def _s(status, remaining=None, odo=40000.0, car="irina", label="Irina's Tesla"):
    return CarRotationStatus(label, status, miles_remaining=remaining, odometer_mi=odo, car=car)


def test_buttons_for_due_soon_overdue_and_not_logged_cars():
    buttons = tire_buttons(
        [
            _s(STATUS_DUE_SOON, 420.4, car="jim", label="Jim's Tesla"),
            _s(STATUS_OVERDUE, -1250, car="irina", label="Irina's Tesla"),
        ]
    )

    assert buttons == [
        {"car": "jim", "label": "Jim's Tesla", "severity": SEVERITY_CAUTION, "sub": "420 mi to go", "odometer_mi": 40000.0},
        {"car": "irina", "label": "Irina's Tesla", "severity": SEVERITY_WARN, "sub": "1,250 mi overdue", "odometer_mi": 40000.0},
    ]


def test_a_car_with_nothing_logged_gets_a_red_button_without_a_made_up_number():
    [button] = tire_buttons([_s(STATUS_NOT_LOGGED)])

    assert (button["severity"], button["sub"]) == (SEVERITY_WARN, "No rotation logged")


@pytest.mark.parametrize("status", [STATUS_OK, STATUS_NO_ODOMETER, STATUS_LOG_MISMATCH])
def test_no_button_unless_due(status):
    assert tire_buttons([_s(status, 3000)]) == []


def test_no_button_without_an_odometer_reading_since_pressing_records_it():
    assert tire_buttons([_s(STATUS_NOT_LOGGED, odo=None), _s(STATUS_OVERDUE, -5, odo=None)]) == []


def test_button_sub_lines_fit_and_overdue_exactly_at_the_interval_says_zero():
    [button] = tire_buttons([_s(STATUS_OVERDUE, 0)])
    assert button["sub"] == "0 mi overdue"


# --- tire_alert_message -------------------------------------------------------


def test_no_text_message_for_cars_that_just_need_a_rotation():
    statuses = [_s(STATUS_DUE_SOON, 100), _s(STATUS_OVERDUE, -100), _s(STATUS_NOT_LOGGED), _s(STATUS_OK, 3000)]
    assert tire_alert_message(statuses) is None


def test_log_mismatch_is_a_warning():
    assert tire_alert_message([_s(STATUS_LOG_MISMATCH, label="Jim's Tesla")]) == (
        SEVERITY_WARN,
        "Check tire log: Jim's Tesla odometer below it",
    )


def test_log_error_alert_is_a_warning():
    assert log_error_alert() == (SEVERITY_WARN, "Tire rotation log unreadable")


# --- record_rotation / log_rotation_now ----------------------------------------


def test_record_rotation_refuses_a_duplicate_unless_replacing(tmp_path):
    path = tmp_path / "log.json"
    first = record_rotation(path, [], _rot("jim", odo=41000), replace_existing=False)

    with pytest.raises(RotationRefused) as exc:
        record_rotation(path, first, _rot("jim", odo=41234), replace_existing=False)
    assert exc.value.code == "duplicate"

    record_rotation(path, first, _rot("jim", odo=41234), replace_existing=True)
    assert [r.odometer_mi for r in load_rotations(path)] == [41234]


def test_log_rotation_now_records_the_current_odometer(recorder, tmp_path):
    path = tmp_path / "log.json"
    save_rotations(path, [_rot("irina", date(2026, 6, 1), 27000)])
    recorder.add(IRINA.odometer_entity, "33300.25", NOW - timedelta(hours=1))
    recorder.add(IRINA.odometer_entity, "unknown", NOW - timedelta(minutes=5))  # Fleet reload

    rotation = log_rotation_now(recorder.conn, path, "irina", NOW)

    assert rotation == Rotation("irina", NOW.date(), 33300.25, "logged from the dashboard")
    assert latest_rotation(load_rotations(path), "irina") == rotation


def test_log_rotation_now_with_nothing_logged_yet(recorder, tmp_path):
    path = tmp_path / "data" / "log.json"
    recorder.add(JIM.odometer_entity, "41234", NOW - timedelta(hours=1))

    log_rotation_now(recorder.conn, path, "jim", NOW)

    assert [r.odometer_mi for r in load_rotations(path)] == [41234]


def test_log_rotation_now_refuses_a_car_that_isnt_due(recorder, tmp_path):
    # e.g. a second press from a page that hasn't refreshed yet
    path = tmp_path / "log.json"
    save_rotations(path, [_rot("irina", NOW.date(), 33300)])
    recorder.add(IRINA.odometer_entity, "33301", NOW - timedelta(minutes=1))

    with pytest.raises(RotationRefused) as exc:
        log_rotation_now(recorder.conn, path, "irina", NOW)

    assert exc.value.code == "not_due"
    assert len(load_rotations(path)) == 1


def test_log_rotation_now_refuses_without_an_odometer_or_for_an_unknown_car(recorder, tmp_path):
    path = tmp_path / "log.json"

    with pytest.raises(RotationRefused) as exc:
        log_rotation_now(recorder.conn, path, "jim", NOW)
    assert exc.value.code == "no_odometer"

    with pytest.raises(RotationRefused) as exc:
        log_rotation_now(recorder.conn, path, "bob", NOW)
    assert exc.value.code == "unknown_car"
    assert not path.exists()


def test_log_rotation_now_never_overwrites_a_damaged_log(recorder, tmp_path):
    path = tmp_path / "log.json"
    path.write_text("{oops")
    recorder.add(JIM.odometer_entity, "41234", NOW - timedelta(hours=1))

    with pytest.raises(RotationLogError):
        log_rotation_now(recorder.conn, path, "jim", NOW)
    assert path.read_text() == "{oops"
