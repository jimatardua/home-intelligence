#!/usr/bin/env python3
"""CLI entry point: generates the home dashboard (index.html + data.json).

Meant to run every 2 minutes via cron -- cheap enough (pure local DB reads
plus one NWS API call) to run that often, and the client-side page refetches
`data.json` on its own 60-second cadence in between runs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import datetime as dt_module

from cigar_dashboard.govee_history import get_battery_statuses
from energy_report.ha_recorder import get_latest_attributes, get_latest_state, open_recorder_db
from home_dashboard.ev_alerts import get_ev_alerts
from home_dashboard.forecast import ForecastError, get_forecast_periods
from home_dashboard.render import (
    DashboardContext,
    ForecastPeriodView,
    TempHistoryPoint,
    app_icon_512_png_bytes,
    apple_touch_icon_png_bytes,
    render_data_json,
    render_html,
    render_manifest_json,
)
from home_dashboard.sun_times import get_sun_times
from home_dashboard.temp_history import (
    OUTDOOR_TEMP_HISTORY_HOURS,
    get_current_carport_temp,
    get_recent_outdoor_temps,
)
from home_dashboard.usage_today import get_usage_today
from site_shared.battery import BatteryStatus, read_battery
from site_shared.favicon import install_favicon_files
from site_shared.output import atomic_write_bytes, atomic_write_text
from site_shared.values import float_or_none
from tire_rotation.rotations import (
    DEFAULT_LOG_PATH as TIRE_LOG_PATH,
    RotationLogError,
    load_rotations,
    log_error_alert,
    read_statuses,
    tire_alert_message,
    tire_buttons,
)
from utilities_dashboard.summary import gas_now

OUTDOOR_TEMP_ENTITY = "sensor.eve_weather_20ebs9901_temperature"
OUTDOOR_HUMIDITY_ENTITY = "sensor.eve_weather_20ebs9901_humidity"
OUTDOOR_BATTERY_ENTITY = "sensor.eve_weather_20ebs9901_battery"
OUTDOOR_BATTERY_LABEL = "Outdoor"
NWS_WEATHER_ENTITY = "weather.nws_40_73657574787062_111_81042551994325_kslc"
CLIMATE_ENTITY = "climate.family_room_family_room"


def _load_previous_forecast(output_dir: Path) -> list[ForecastPeriodView]:
    """Reuse the last-written data.json's forecast on a transient NWS failure.

    A brief NWS outage shouldn't blank out the forecast strip -- stale
    forecast data from a few minutes ago is still far more useful than
    nothing, same "don't fabricate, but don't discard good data either"
    principle as the rest of this project.
    """
    data_path = output_dir / "data.json"
    if not data_path.exists():
        return []
    try:
        previous = json.loads(data_path.read_text(encoding="utf-8"))
        return [
            ForecastPeriodView(
                name=p["name"],
                is_daytime=p["is_daytime"],
                temperature_f=p["temperature_f"],
                short_forecast=p["short_forecast"],
                precip_probability_pct=p["precip_probability_pct"],
                icon_category=p.get("icon_category"),
            )
            for p in previous.get("forecast", [])
        ]
    except (json.JSONDecodeError, KeyError, OSError):
        return []


def get_batteries(conn, now_local: dt_module.datetime) -> list[BatteryStatus]:
    """Every battery-powered sensor the strip shows, in display order: the
    outdoor Eve Weather first (where the lone battery readout used to be),
    then the three Govee cigar sensors."""
    return [
        read_battery(conn, OUTDOOR_BATTERY_ENTITY, OUTDOOR_BATTERY_LABEL, now_local),
        *get_battery_statuses(conn, now_local).values(),
    ]


def get_tire_strip(conn, log_path: Path, now_local: dt_module.datetime) -> tuple[tuple[str, str] | None, list[dict]]:
    """(text alert, buttons) for the strip's tire-rotation part. A damaged
    log becomes a visible message with no buttons -- never "nothing
    logged" (which would offer buttons on bad data) and never an exception
    that takes the whole dashboard down."""
    try:
        rotations = load_rotations(log_path)
    except RotationLogError as exc:
        print(f"tire rotation log: {exc}", file=sys.stderr)
        return log_error_alert(), []
    statuses = read_statuses(conn, rotations, now_local)
    return tire_alert_message(statuses), tire_buttons(statuses)


def _build_context(db_path: Path, output_dir: Path, tire_log: Path = TIRE_LOG_PATH) -> DashboardContext:
    now_local = dt_module.datetime.now().astimezone()
    conn = open_recorder_db(db_path)

    outdoor_temp_f = float_or_none(get_latest_state(conn, OUTDOOR_TEMP_ENTITY))
    outdoor_humidity_pct = float_or_none(get_latest_state(conn, OUTDOOR_HUMIDITY_ENTITY))
    condition = get_latest_state(conn, NWS_WEATHER_ENTITY)

    climate_attrs = get_latest_attributes(conn, CLIMATE_ENTITY)
    hvac_mode = get_latest_state(conn, CLIMATE_ENTITY)

    usage = get_usage_today(conn, now_local)
    sun_times = get_sun_times(now_local.date())

    try:
        forecast_periods = [
            ForecastPeriodView(
                name=p.name,
                is_daytime=p.is_daytime,
                temperature_f=p.temperature_f,
                short_forecast=p.short_forecast,
                precip_probability_pct=p.precip_probability_pct,
                icon_category=p.icon_category,
            )
            for p in get_forecast_periods()
        ]
    except ForecastError:
        forecast_periods = _load_previous_forecast(output_dir)

    batteries = get_batteries(conn, now_local)
    temp_history = [
        TempHistoryPoint(at_local=p.at_local, temp_f=p.temp_f)
        for p in get_recent_outdoor_temps(conn, now_local, hours=OUTDOOR_TEMP_HISTORY_HOURS)
    ]
    carport_temp_f = get_current_carport_temp(conn)
    gas = gas_now(conn, now_local)
    tire_alert, tire_buttons_ = get_tire_strip(conn, tire_log, now_local)
    ev_alerts = get_ev_alerts(conn, now_local)

    return DashboardContext(
        generated_at=now_local,
        outdoor_temp_f=outdoor_temp_f,
        outdoor_humidity_pct=outdoor_humidity_pct,
        condition=condition,
        batteries=batteries,
        indoor_temp_f=float_or_none(climate_attrs.get("current_temperature")),
        indoor_humidity_pct=float_or_none(climate_attrs.get("current_humidity")),
        hvac_mode=hvac_mode,
        hvac_action=climate_attrs.get("hvac_action"),
        setpoint_f=float_or_none(climate_attrs.get("temperature")),
        setpoint_low_f=float_or_none(climate_attrs.get("target_temp_low")),
        setpoint_high_f=float_or_none(climate_attrs.get("target_temp_high")),
        sunrise=sun_times.sunrise,
        sunset=sun_times.sunset,
        usage_today_ac_kwh=usage.ac_kwh,
        usage_today_ev_kwh=usage.ev_kwh,
        forecast_periods=forecast_periods,
        outdoor_temp_history=temp_history,
        carport_temp_f=carport_temp_f,
        gas=gas,
        tire_alert=tire_alert,
        tire_buttons=tire_buttons_,
        ev_alerts=ev_alerts,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--tire-log", type=Path, default=TIRE_LOG_PATH)
    args = parser.parse_args()

    ctx = _build_context(args.db_path, args.output_dir, args.tire_log)
    atomic_write_text(args.output_dir / "index.html", render_html(ctx))
    atomic_write_text(args.output_dir / "data.json", render_data_json(ctx))
    # manifest.json/icons never depend on ctx, but are regenerated every run
    # anyway since output/ is entirely cron-owned -- there's no other
    # mechanism to place a static file there (see docs/home-dashboard.md).
    atomic_write_text(args.output_dir / "manifest.json", render_manifest_json())
    atomic_write_bytes(args.output_dir / "apple-touch-icon.png", apple_touch_icon_png_bytes())
    atomic_write_bytes(args.output_dir / "icon-512.png", app_icon_512_png_bytes())
    install_favicon_files(args.output_dir)
    print(
        f"Wrote {args.output_dir}/index.html, data.json, manifest.json, "
        "apple-touch-icon.png, icon-512.png, and favicon files"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
