"""When each Tesla is due for a tire rotation.

Two inputs: a small hand-maintained log of past rotations (car, date,
odometer), and each car's live odometer from Home Assistant's Tesla Fleet
integration. The output is one line for the home dashboard's bottom strip,
or nothing when no car is close to due. See docs/tire-rotation.md.

Why a log file rather than inferring rotations from the data: nothing the
car reports changes when its tires are rotated, so the only record is the
one a person writes down.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from energy_report.ha_recorder import get_last_numeric_reading
from site_shared.output import atomic_write_text


@dataclass(frozen=True)
class Car:
    key: str  # what the log and the CLI call it
    label: str  # what the dashboard calls it
    odometer_entity: str


CARS: dict[str, Car] = {
    car.key: car
    for car in (
        Car("jim", "Jim's Tesla", "sensor.jim_s_tesla_odometer"),
        Car("irina", "Irina's Tesla", "sensor.irina_s_tesla_odometer"),
    )
}

# Tesla's own guidance for the Model Y (both cars): rotate every 6,250
# miles, or sooner if tread depth differs by 2/32" or more.
ROTATION_INTERVAL_MI = 6250

# Start warning this far ahead: a few weeks of ordinary driving, enough to
# book a slot without the line sitting on the screen for months.
DUE_SOON_MI = 500

# Outside every package directory that deploy.sh rsyncs with --delete, so
# no deploy can ever remove it.
DEFAULT_LOG_PATH = Path("/opt/home-intelligence/data/tire_rotations.json")

STATUS_OK = "ok"
STATUS_DUE_SOON = "due_soon"
STATUS_OVERDUE = "overdue"
STATUS_NOT_LOGGED = "not_logged"
STATUS_NO_ODOMETER = "no_odometer"
STATUS_LOG_MISMATCH = "log_mismatch"

# The two colors the strip already uses for batteries: caution (amber) for
# "act soon", warn (red) for "act now / something is wrong".
SEVERITY_CAUTION = "caution"
SEVERITY_WARN = "warn"


class RotationLogError(Exception):
    """The log file exists but can't be read or doesn't make sense."""


@dataclass(frozen=True)
class Rotation:
    car: str
    on: date
    odometer_mi: float
    note: str = ""

    def as_dict(self) -> dict:
        out = {"car": self.car, "date": self.on.isoformat(), "odometer_mi": self.odometer_mi}
        if self.note:
            out["note"] = self.note
        return out


def load_rotations(path: Path) -> list[Rotation]:
    """Every rotation in the log. A missing file is an empty log (nothing
    logged yet); anything else wrong raises RotationLogError, so a damaged
    log is reported instead of silently treated as empty."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RotationLogError(f"can't read {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("rotations"), list):
        raise RotationLogError(f'{path}: expected {{"rotations": [...]}}')
    return [_parse_entry(entry, i) for i, entry in enumerate(raw["rotations"])]


def _parse_entry(entry: object, index: int) -> Rotation:
    where = f"rotation #{index + 1}"
    if not isinstance(entry, dict):
        raise RotationLogError(f"{where}: not an object")
    car = entry.get("car")
    if car not in CARS:
        raise RotationLogError(f"{where}: unknown car {car!r} (expected one of {sorted(CARS)})")
    try:
        on = date.fromisoformat(entry["date"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RotationLogError(f"{where}: bad or missing date") from exc
    odometer = entry.get("odometer_mi")
    if isinstance(odometer, bool) or not isinstance(odometer, (int, float)) or odometer < 0:
        raise RotationLogError(f"{where}: odometer_mi must be a non-negative number")
    note = entry.get("note", "")
    if not isinstance(note, str):
        raise RotationLogError(f"{where}: note must be text")
    return Rotation(car=car, on=on, odometer_mi=float(odometer), note=note)


def save_rotations(path: Path, rotations: list[Rotation]) -> None:
    """Writes the whole log atomically, sorted by car then date."""
    ordered = sorted(rotations, key=lambda r: (r.car, r.on))
    atomic_write_text(path, json.dumps({"rotations": [r.as_dict() for r in ordered]}, indent=2) + "\n")


@dataclass(frozen=True)
class CarRotationStatus:
    label: str
    status: str
    miles_since: float | None = None  # since the last logged rotation
    miles_remaining: float | None = None  # negative once overdue


def classify(label: str, last_rotation: Rotation | None, odometer_mi: float | None) -> CarRotationStatus:
    """Pure decision for one car.

    No odometer reading is "no_odometer", which stays quiet on the strip:
    the car simply hasn't reported since its sensor was enabled. An odometer
    *below* the logged reading can't happen in reality, so it's reported as
    a log problem rather than shown as negative miles.
    """
    if last_rotation is None:
        return CarRotationStatus(label, STATUS_NOT_LOGGED)
    if odometer_mi is None:
        return CarRotationStatus(label, STATUS_NO_ODOMETER)
    since = odometer_mi - last_rotation.odometer_mi
    if since < 0:
        return CarRotationStatus(label, STATUS_LOG_MISMATCH, miles_since=since)
    remaining = ROTATION_INTERVAL_MI - since
    if remaining <= 0:
        status = STATUS_OVERDUE
    elif remaining <= DUE_SOON_MI:
        status = STATUS_DUE_SOON
    else:
        status = STATUS_OK
    return CarRotationStatus(label, status, miles_since=since, miles_remaining=remaining)


def latest_rotation(rotations: list[Rotation], car_key: str) -> Rotation | None:
    """The car's most recent rotation by date (then odometer, for two on
    one day)."""
    mine = [r for r in rotations if r.car == car_key]
    return max(mine, key=lambda r: (r.on, r.odometer_mi), default=None)


def read_statuses(conn: sqlite3.Connection, rotations: list[Rotation], now: datetime) -> list[CarRotationStatus]:
    """Every car's status, in CARS order.

    Uses the last *numeric* odometer state, so the "unknown" HA records
    after every Tesla Fleet reload is never mistaken for a reading, and a
    sleeping car keeps its last (still correct: it isn't moving) number.
    """
    return [
        classify(
            car.label,
            latest_rotation(rotations, car.key),
            get_last_numeric_reading(conn, car.odometer_entity, now).value,
        )
        for car in CARS.values()
    ]


def tire_alert_message(statuses: list[CarRotationStatus]) -> tuple[str, str] | None:
    """(severity, text) for the strip, or None when nothing needs doing.

    Up to three groups, worst first: a log mismatch, then "Rotate tires:"
    with each due car (overdue before due soon), then "Log tire rotation:"
    with each car that has nothing logged. The severity is the worst one
    present. ok and no_odometer cars say nothing.

    Grouped so each verb appears once: the strip shares its row with four
    battery readouts, which leaves roughly 75 characters on the kitchen
    iPad before the text wraps.
    """
    mismatch = [s.label for s in statuses if s.status == STATUS_LOG_MISMATCH]
    overdue = [s for s in statuses if s.status == STATUS_OVERDUE]
    due_soon = [s for s in statuses if s.status == STATUS_DUE_SOON]
    not_logged = [s.label for s in statuses if s.status == STATUS_NOT_LOGGED]

    groups: list[str] = []
    if mismatch:
        groups.append(f"Check tire log: {_join(mismatch)} odometer below it")
    rotate = [f"{s.label} {_miles(-_remaining(s))} overdue" for s in overdue]
    rotate += [f"{s.label} in {_miles(_remaining(s))}" for s in due_soon]
    if rotate:
        groups.append("Rotate tires: " + " · ".join(rotate))
    if not_logged:
        groups.append("Log tire rotation: " + _join(not_logged))
    if not groups:
        return None
    severity = SEVERITY_WARN if (mismatch or overdue) else SEVERITY_CAUTION
    return severity, " · ".join(groups)


def _remaining(s: CarRotationStatus) -> float:
    return s.miles_remaining if s.miles_remaining is not None else 0.0


def _join(labels: list[str]) -> str:
    return ", ".join(labels)


def log_error_alert() -> tuple[str, str]:
    """The strip message when the log itself can't be read."""
    return SEVERITY_WARN, "Tire rotation log unreadable"


def _miles(value: float) -> str:
    return f"{max(0.0, value):,.0f} mi"
