"""When each Tesla is due for a tire rotation.

Two inputs: a small hand-maintained log of past rotations (car, date,
odometer), and each car's live odometer from Home Assistant's Tesla Fleet
integration. The output is a button per car that's due, for the home
dashboard's bottom strip; pressing one records the car's current odometer
(log_rotation_now, via the control panel's backend). See
docs/tire-rotation.md.

Why a log file rather than inferring rotations from the data: nothing the
car reports changes when its tires are rotated, so the only record is the
one a person writes down.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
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
DEFAULT_DB_PATH = Path("/var/lib/homeassistant/homeassistant/home-assistant_v2.db")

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
    odometer_mi: float | None = None  # the reading this was decided from
    car: str = ""  # CARS key; set by read_statuses()


def classify(label: str, last_rotation: Rotation | None, odometer_mi: float | None) -> CarRotationStatus:
    """Pure decision for one car.

    Nothing logged is "not_logged" -- treated as due (there's no baseline,
    so as far as this knows the car has never been rotated). No odometer
    reading is "no_odometer": the car hasn't reported since its sensor was
    enabled. An odometer *below* the logged reading can't happen in
    reality, so it's reported as a log problem rather than negative miles.
    """
    if last_rotation is None:
        return CarRotationStatus(label, STATUS_NOT_LOGGED, odometer_mi=odometer_mi)
    if odometer_mi is None:
        return CarRotationStatus(label, STATUS_NO_ODOMETER)
    since = odometer_mi - last_rotation.odometer_mi
    if since < 0:
        return CarRotationStatus(label, STATUS_LOG_MISMATCH, miles_since=since, odometer_mi=odometer_mi)
    remaining = ROTATION_INTERVAL_MI - since
    if remaining <= 0:
        status = STATUS_OVERDUE
    elif remaining <= DUE_SOON_MI:
        status = STATUS_DUE_SOON
    else:
        status = STATUS_OK
    return CarRotationStatus(label, status, miles_since=since, miles_remaining=remaining, odometer_mi=odometer_mi)


def latest_rotation(rotations: list[Rotation], car_key: str) -> Rotation | None:
    """The car's most recent rotation by date (then odometer, for two on
    one day)."""
    mine = [r for r in rotations if r.car == car_key]
    return max(mine, key=lambda r: (r.on, r.odometer_mi), default=None)


def current_odometer(conn: sqlite3.Connection, car: Car, now: datetime) -> float | None:
    """The car's last *numeric* odometer state, so the "unknown" HA records
    after every Tesla Fleet reload is never mistaken for a reading, and a
    sleeping car keeps its last (still correct: it isn't moving) number."""
    return get_last_numeric_reading(conn, car.odometer_entity, now).value


def read_status(conn: sqlite3.Connection, rotations: list[Rotation], car: Car, now: datetime) -> CarRotationStatus:
    status = classify(car.label, latest_rotation(rotations, car.key), current_odometer(conn, car, now))
    return replace(status, car=car.key)


def read_statuses(conn: sqlite3.Connection, rotations: list[Rotation], now: datetime) -> list[CarRotationStatus]:
    """Every car's status, in CARS order."""
    return [read_status(conn, rotations, car, now) for car in CARS.values()]


# --- the dashboard's buttons ---------------------------------------------------

# A car gets a button in exactly these states, and only once it has an
# odometer reading: pressing the button records that reading.
BUTTON_STATUSES = frozenset({STATUS_DUE_SOON, STATUS_OVERDUE, STATUS_NOT_LOGGED})


def has_button(s: CarRotationStatus) -> bool:
    return s.status in BUTTON_STATUSES and s.odometer_mi is not None


def tire_buttons(statuses: list[CarRotationStatus]) -> list[dict]:
    """One button per car that needs a rotation, in CARS order: title is
    the car, sub-line the miles to go / overdue. Yellow (caution) while
    still to go, red (warn) once overdue or with nothing logged."""
    buttons = []
    for s in statuses:
        if not has_button(s):
            continue
        if s.status == STATUS_DUE_SOON:
            severity, sub = SEVERITY_CAUTION, f"{_miles(_remaining(s))} to go"
        elif s.status == STATUS_OVERDUE:
            severity, sub = SEVERITY_WARN, f"{_miles(-_remaining(s))} overdue"
        else:
            severity, sub = SEVERITY_WARN, "No rotation logged"
        buttons.append(
            {"car": s.car, "label": s.label, "severity": severity, "sub": sub, "odometer_mi": s.odometer_mi}
        )
    return buttons


def tire_alert_message(statuses: list[CarRotationStatus]) -> tuple[str, str] | None:
    """(severity, text) for the strip, or None. Only for what a button
    can't fix: a car whose odometer reads below its logged rotation (almost
    always a typo in the log)."""
    mismatch = [s.label for s in statuses if s.status == STATUS_LOG_MISMATCH]
    if not mismatch:
        return None
    return SEVERITY_WARN, f"Check tire log: {', '.join(mismatch)} odometer below it"


def log_error_alert() -> tuple[str, str]:
    """The strip message when the log itself can't be read."""
    return SEVERITY_WARN, "Tire rotation log unreadable"


def _remaining(s: CarRotationStatus) -> float:
    return s.miles_remaining if s.miles_remaining is not None else 0.0


def _miles(value: float) -> str:
    return f"{max(0.0, value):,.0f} mi"


# --- recording a rotation ------------------------------------------------------


class RotationRefused(Exception):
    """A rotation wasn't recorded, for a reason the person needs to see.
    `code` is a short machine-readable reason for the HTTP API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def record_rotation(log_path: Path, rotations: list[Rotation], new: Rotation, replace_existing: bool) -> list[Rotation]:
    """The log with `new` added and saved; refuses a second entry for the
    same car and date unless `replace_existing`."""
    same_day = [r for r in rotations if r.car == new.car and r.on == new.on]
    if same_day and not replace_existing:
        raise RotationRefused(
            "duplicate",
            f"{CARS[new.car].label} already has a rotation logged on {new.on} "
            f"at {same_day[0].odometer_mi:,.1f} mi; pass --replace to overwrite it",
        )
    updated = [r for r in rotations if not (r.car == new.car and r.on == new.on)] + [new]
    save_rotations(log_path, updated)
    return updated


def log_rotation_now(conn: sqlite3.Connection, log_path: Path, car_key: str, now: datetime) -> Rotation:
    """What the dashboard button does: record the car's current odometer
    as today's rotation.

    Re-checks on the server that the car really has a button right now, so
    a page left open from before (or a second device) can't log again:
    once logged, the car is "ok" and this refuses.
    """
    car = CARS.get(car_key)
    if car is None:
        raise RotationRefused("unknown_car", f"unknown car {car_key!r}")
    rotations = load_rotations(log_path)  # RotationLogError propagates
    status = read_status(conn, rotations, car, now)
    if status.odometer_mi is None:
        raise RotationRefused("no_odometer", f"{car.label} hasn't reported an odometer reading yet")
    if status.status not in BUTTON_STATUSES:
        raise RotationRefused("not_due", f"{car.label} isn't due for a rotation (status: {status.status})")
    new = Rotation(car.key, now.date(), status.odometer_mi, "logged from the dashboard")
    record_rotation(log_path, rotations, new, replace_existing=False)
    return new
