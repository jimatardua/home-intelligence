"""Tests for the log_rotation CLI: odometer lookup, explicit odometer,
duplicates, and the errors it must print instead of writing a bad entry."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from tire_rotation.log_rotation import lookup_moment, main
from tire_rotation.rotations import CARS, Rotation, load_rotations, save_rotations

from .conftest import NOW, TZ

IRINA = CARS["irina"].odometer_entity


def _run(tmp_path, db_path, *args):
    log = tmp_path / "data" / "tire_rotations.json"
    code = main(["--log", str(log), "--db-path", str(db_path), *args], now=NOW)
    return code, log


def test_lookup_moment():
    assert lookup_moment(NOW.date(), None, NOW) == NOW
    assert lookup_moment(NOW.date(), time(13, 30), NOW) == datetime(2026, 12, 11, 13, 30, tzinfo=TZ)
    assert lookup_moment(date(2026, 12, 10), None, NOW) == datetime(2026, 12, 10, 23, 59, 59, tzinfo=TZ)


def test_logs_the_ha_odometer_at_the_given_time(tmp_path, recorder_file, capsys):
    recorder, db = recorder_file
    recorder.add(IRINA, "33161.49", datetime(2026, 12, 11, 11, 2, tzinfo=TZ))
    recorder.add(IRINA, "33170.2", datetime(2026, 12, 11, 13, 10, tzinfo=TZ))  # at the shop
    recorder.add(IRINA, "unknown", datetime(2026, 12, 11, 13, 20, tzinfo=TZ))
    recorder.add(IRINA, "33179.9", datetime(2026, 12, 11, 14, 30, tzinfo=TZ))  # home again

    code, log = _run(tmp_path, db, "--car", "irina", "--at", "13:45")

    assert code == 0
    assert load_rotations(log) == [Rotation("irina", date(2026, 12, 11), 33170.2)]
    out = capsys.readouterr().out
    assert "33,170.2 mi" in out and "2026-12-11 13:10" in out  # shows which reading it used


def test_explicit_odometer_skips_the_lookup(tmp_path, recorder_file):
    _, db = recorder_file

    code, log = _run(tmp_path, db, "--car", "jim", "--date", "2026-12-10", "--odometer", "41234.5", "--note", "home")

    assert code == 0
    assert load_rotations(log) == [Rotation("jim", date(2026, 12, 10), 41234.5, "home")]


def test_no_ha_reading_is_an_error_not_a_zero(tmp_path, recorder_file, capsys):
    _, db = recorder_file

    code, log = _run(tmp_path, db, "--car", "jim", "--date", "2026-12-10")

    assert code == 1
    assert not log.exists()
    assert "pass --odometer" in capsys.readouterr().err


def test_duplicate_car_and_date_is_refused_unless_replace(tmp_path, recorder_file, capsys):
    _, db = recorder_file
    _run(tmp_path, db, "--car", "jim", "--date", "2026-12-10", "--odometer", "41000")

    code, log = _run(tmp_path, db, "--car", "jim", "--date", "2026-12-10", "--odometer", "41234")
    assert code == 1
    assert "--replace" in capsys.readouterr().err
    assert load_rotations(log)[0].odometer_mi == 41000

    code, log = _run(tmp_path, db, "--car", "jim", "--date", "2026-12-10", "--odometer", "41234", "--replace")
    assert code == 0
    assert load_rotations(log) == [Rotation("jim", date(2026, 12, 10), 41234)]


def test_other_entries_are_kept(tmp_path, recorder_file):
    _, db = recorder_file
    log = tmp_path / "data" / "tire_rotations.json"
    save_rotations(log, [Rotation("irina", date(2026, 6, 1), 27000)])

    code, _ = _run(tmp_path, db, "--car", "irina", "--odometer", "33170")

    assert code == 0
    assert [r.odometer_mi for r in load_rotations(log)] == [27000, 33170]


def test_a_damaged_log_is_not_overwritten(tmp_path, recorder_file, capsys):
    _, db = recorder_file
    log = tmp_path / "data" / "tire_rotations.json"
    log.parent.mkdir()
    log.write_text("{oops")

    code, _ = _run(tmp_path, db, "--car", "irina", "--odometer", "33170")

    assert code == 1
    assert log.read_text() == "{oops"
    assert "can't read" in capsys.readouterr().err


def test_future_date_is_refused(tmp_path, recorder_file):
    _, db = recorder_file
    tomorrow = (NOW + timedelta(days=1)).date().isoformat()

    code, log = _run(tmp_path, db, "--car", "irina", "--date", tomorrow, "--odometer", "1")

    assert code == 2
    assert not log.exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--car", "bob", "--odometer", "1"],
        ["--car", "jim", "--odometer", "-1"],
        ["--car", "jim", "--odometer", "1", "--at", "13:00"],
    ],
)
def test_bad_arguments_exit_without_writing(tmp_path, recorder_file, args):
    _, db = recorder_file
    with pytest.raises(SystemExit):
        _run(tmp_path, db, *args)
    assert not (tmp_path / "data").exists()
