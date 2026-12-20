"""EV charging alerts for the dashboard's bottom strip.

The alert logic lives in Home Assistant (ha_config/custom_templates/
ev_charging.jinja, see docs/ev-charging-alerts.md); this module only reads
the three template binary sensors it drives from the recorder, waits out
the same hold times the phone notifications use, and words them for the
strip. Nothing here decides whether a car is stalled.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from cars_dashboard.fleet import FLEET_CARS
from energy_report.ha_recorder import get_current_state_since, get_last_known_state, get_latest_attributes
from site_shared.values import float_or_none
from tire_rotation.rotations import SEVERITY_CAUTION, SEVERITY_WARN

STALLED_ENTITY = "binary_sensor.ev_charging_stalled"

# The same holds as the notifying automations in ha_config/packages/
# ev_charging.yaml, so the strip and the phone agree, and a car that takes
# a minute or two to start drawing power doesn't flash the strip red.
STALLED_HOLD = timedelta(minutes=20)
LIMIT_LOW_HOLD = timedelta(minutes=30)


def limit_low_entity(prefix: str) -> str:
    return f"binary_sensor.{prefix}_charge_limit_low"


def _on_for(conn: sqlite3.Connection, entity_id: str, now: datetime, hold: timedelta) -> bool:
    current = get_current_state_since(conn, entity_id)
    return current is not None and current.state == "on" and now - current.at_local >= hold


def _car_label(prefix: str) -> str | None:
    for car in FLEET_CARS:
        if car.prefix == prefix:
            return car.label
    return None


def stalled_text(reason: str, car_label: str | None) -> str:
    """The strip's wording for each reason ev_stall_reason() gives."""
    if reason == "charger_negotiating":
        return "Wall Connector stuck negotiating: cycle its breaker"
    if reason == "charger_error":
        return "Wall Connector reports an error"
    return f"{car_label or 'Car'} plugged in but not charging"


def stalled_alert(conn: sqlite3.Connection, now: datetime) -> tuple[str, str] | None:
    if not _on_for(conn, STALLED_ENTITY, now, STALLED_HOLD):
        return None
    attrs = get_latest_attributes(conn, STALLED_ENTITY)
    return SEVERITY_WARN, stalled_text(attrs.get("reason") or "", _car_label(attrs.get("car") or ""))


def limit_low_alerts(conn: sqlite3.Connection, now: datetime) -> list[tuple[str, str]]:
    alerts = []
    for car in FLEET_CARS:
        if not _on_for(conn, limit_low_entity(car.prefix), now, LIMIT_LOW_HOLD):
            continue
        # The sensor holds "on" while Fleet reports "unknown", so read the
        # last real limit rather than the latest row.
        known = get_last_known_state(conn, car.entity("number", "charge_limit"))
        pct = float_or_none(known.state) if known else None
        limit = "set low" if pct is None else f"{pct:.0f}%"
        alerts.append((SEVERITY_CAUTION, f"{car.label} charge limit {limit} (usually 80%)"))
    return alerts


def get_ev_alerts(conn: sqlite3.Connection, now: datetime) -> list[tuple[str, str]]:
    """(severity, text) messages for the strip, most urgent first: a stalled
    charge (red) before low charge limits (amber)."""
    stalled = stalled_alert(conn, now)
    return ([stalled] if stalled else []) + limit_low_alerts(conn, now)
