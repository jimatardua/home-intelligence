#!/usr/bin/env python3
"""Record a tire rotation in the rotation log.

Run on domus, from /opt/home-intelligence:

    python3 -m tire_rotation.log_rotation --car irina                    # today, odometer now
    python3 -m tire_rotation.log_rotation --car irina --at 13:30         # today, odometer at 13:30
    python3 -m tire_rotation.log_rotation --car jim --date 2026-12-10 --odometer 41234

Without --odometer, the reading is HA's last real odometer value at or
before --date/--at (end of that day if no --at; now, for today). The value
and the time it was recorded are printed so a stale or surprising number
is obvious. Refuses a second entry for the same car and date unless
--replace is given.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time
from pathlib import Path

from energy_report.archive_loader import LOCAL_TZ
from energy_report.ha_recorder import get_last_numeric_value_at_or_before, open_recorder_db
from tire_rotation.rotations import (
    CARS,
    DEFAULT_LOG_PATH,
    Rotation,
    RotationLogError,
    load_rotations,
    save_rotations,
)

DEFAULT_DB_PATH = Path("/var/lib/homeassistant/homeassistant/home-assistant_v2.db")


class LogRotationError(Exception):
    """A problem the user needs to fix; printed without a traceback."""


def lookup_moment(on: date, at: time | None, now: datetime) -> datetime:
    """The instant whose odometer reading counts as "at the rotation"."""
    if at is not None:
        return datetime.combine(on, at, tzinfo=LOCAL_TZ)
    if on == now.date():
        return now
    return datetime.combine(on, time(23, 59, 59), tzinfo=LOCAL_TZ)


def record_rotation(
    log_path: Path,
    rotations: list[Rotation],
    new: Rotation,
    replace: bool,
) -> list[Rotation]:
    """The log with `new` added; raises if it would duplicate a car+date."""
    same_day = [r for r in rotations if r.car == new.car and r.on == new.on]
    if same_day and not replace:
        raise LogRotationError(
            f"{CARS[new.car].label} already has a rotation logged on {new.on} "
            f"at {same_day[0].odometer_mi:,.1f} mi; pass --replace to overwrite it"
        )
    kept = [r for r in rotations if not (r.car == new.car and r.on == new.on)]
    updated = kept + [new]
    save_rotations(log_path, updated)
    return updated


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--car", required=True, choices=sorted(CARS))
    parser.add_argument("--date", type=date.fromisoformat, help="YYYY-MM-DD (default: today)")
    parser.add_argument("--at", type=time.fromisoformat, help="HH:MM local time, to look up the odometer then")
    parser.add_argument("--odometer", type=float, help="miles; skips the HA lookup")
    parser.add_argument("--note", default="")
    parser.add_argument("--replace", action="store_true", help="overwrite an entry for the same car and date")
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG_PATH)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    if args.odometer is not None and args.at is not None:
        parser.error("--at only applies to the HA lookup; give --odometer or --at, not both")
    if args.odometer is not None and args.odometer < 0:
        parser.error("--odometer must not be negative")
    return args


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    args = _parse_args(argv)
    now = now or datetime.now(LOCAL_TZ)
    car = CARS[args.car]
    on = args.date or now.date()
    if on > now.date():
        print(f"error: {on} is in the future", file=sys.stderr)
        return 2

    try:
        rotations = load_rotations(args.log)
        if args.odometer is not None:
            odometer = args.odometer
            source = "given on the command line"
        else:
            moment = lookup_moment(on, args.at, now)
            found = get_last_numeric_value_at_or_before(open_recorder_db(args.db_path), car.odometer_entity, moment)
            if found is None:
                raise LogRotationError(
                    f"HA has no {car.odometer_entity} reading at or before {moment:%Y-%m-%d %H:%M}; "
                    "pass --odometer"
                )
            odometer, read_at = found
            source = f"HA reading from {read_at:%Y-%m-%d %H:%M %Z}"
        record_rotation(args.log, rotations, Rotation(args.car, on, odometer, args.note), args.replace)
    except (RotationLogError, LogRotationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"Logged {car.label} tire rotation on {on}: {odometer:,.1f} mi ({source}) -> {args.log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
