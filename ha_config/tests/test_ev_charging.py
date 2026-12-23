"""Tests for ha_config's EV charging alerts, rendered by Home Assistant's own
template engine (custom_templates/ev_charging.jinja) and checked against the
package that wires them up (packages/ev_charging.yaml).

Needs the real `homeassistant` package (2026.x needs Python >= 3.14.2), like
custom_components/sensus_analytics's sensor tests. From the repo root:

    python3.14 -m venv /tmp/ha-venv
    /tmp/ha-venv/bin/pip install homeassistant==2026.12.2 pytest
    /tmp/ha-venv/bin/python -m pytest ha_config/tests -q

The scenario values come from HA's recorder on domus: the stall on
2026-12-19 (Jim's Tesla plugged in at 13:27 at 69% of an 80% limit, Wall
Connector "ready" and 0.0 kWh until 14:56) and Irina's limit at 50%
from 2026-12-15 to 12-18.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
import re
import shutil
from unittest.mock import patch

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template, async_load_custom_templates
from homeassistant.setup import async_setup_component
import homeassistant.util.dt as dt_util
from homeassistant.util.yaml import load_yaml
import pytest

HA_CONFIG = Path(__file__).resolve().parent.parent
TZ = "America/Denver"

# 2026-12-19 is a Saturday; 2026-12-18 a Friday.
SAT_1350 = (2026, 12, 19, 13, 50)
FRI_1900 = (2026, 12, 18, 19, 0)
FRI_2230 = (2026, 12, 18, 22, 30)
FRI_1759 = (2026, 12, 18, 17, 59)

REASON = "{% from 'ev_charging.jinja' import ev_stall_reason %}{{ ev_stall_reason() | trim }}"
MESSAGE = "{% from 'ev_charging.jinja' import ev_stall_message %}{{ ev_stall_message() | trim }}"
PLUGGED = "{% from 'ev_charging.jinja' import ev_plugged_car %}{{ ev_plugged_car() | trim }}"


def render(template: str, states: dict[str, str], when=SAT_1350, variables: dict | None = None) -> str:
    """Render `template` with HA's engine, the given entity states, and now() fixed at `when` (Denver)."""

    async def _run() -> str:
        hass = HomeAssistant(str(HA_CONFIG))
        await hass.config.async_set_time_zone(TZ)
        await async_load_custom_templates(hass)
        for entity_id, state in states.items():
            hass.states.async_set(entity_id, state)
        fixed = datetime(*when, tzinfo=dt_util.get_default_time_zone())
        try:
            with (
                patch("homeassistant.util.dt.now", return_value=fixed),
                patch("homeassistant.util.dt.utcnow", return_value=dt_util.as_utc(fixed)),
            ):
                return str(Template(template, hass).async_render(variables or {}, parse_result=False)).strip()
        finally:
            await hass.async_stop(force=True)

    return asyncio.run(_run())


def wall(status: str = "ready", connected: str = "on", session_kwh: str = "0.0") -> dict[str, str]:
    return {
        "sensor.tesla_wall_connector_status": status,
        "binary_sensor.tesla_wall_connector_vehicle_connected": connected,
        "sensor.tesla_wall_connector_session_energy": session_kwh,
    }


def car(key: str, cable: str = "on", charging: str = "stopped", level: str = "69", limit: str = "80") -> dict[str, str]:
    return {
        f"binary_sensor.{key}_charge_cable": cable,
        f"sensor.{key}_charging": charging,
        f"sensor.{key}_battery_level": level,
        f"number.{key}_charge_limit": limit,
    }


def fleet_unknown(key: str) -> dict[str, str]:
    return car(key, cable="unknown", charging="unknown", level="unknown", limit="unknown")


def stall_19_dec() -> dict[str, str]:
    """The real 2026-12-19 stall: Jim's car plugged in, stopped at 69% of 80%; Irina's car away."""
    return {**wall(), **car("jim_s_tesla"), **car("irina_s_tesla", cable="off", charging="disconnected", level="80")}


# --- ev_stall_reason ----------------------------------------------------------


def test_real_19_dec_stall_is_below_limit():
    assert render(REASON, stall_19_dec()) == "below_limit"


def test_real_19_dec_stall_message_names_car_level_and_limit():
    msg = render(MESSAGE, stall_19_dec())
    assert msg.startswith("Jim's Tesla is plugged in at 69% (limit 80%) but hasn't charged for 20 minutes.")


def test_charging_is_fine():
    assert render(REASON, {**stall_19_dec(), **wall(status="charging", session_kwh="1.2")}) == ""


def test_nothing_connected_is_fine():
    assert render(REASON, {**stall_19_dec(), **wall(status="not_connected", connected="off")}) == ""


@pytest.mark.parametrize("status", ["unknown", "unavailable"])
def test_wall_connector_dropout_is_not_a_stall(status):
    # The Wall Connector flapped to unavailable dozens of times on 12-18 01:00-03:41.
    assert render(REASON, {**stall_19_dec(), **wall(status=status)}) == ""


def test_complete_is_fine_even_below_limit_reading():
    states = {**stall_19_dec(), **car("jim_s_tesla", charging="complete", level="69")}
    assert render(REASON, states) == ""


def test_within_margin_of_limit_is_fine():
    assert render(REASON, {**stall_19_dec(), **car("jim_s_tesla", level="78")}) == ""


def test_just_past_margin_is_a_stall():
    assert render(REASON, {**stall_19_dec(), **car("jim_s_tesla", level="77.9")}) == "below_limit"


def test_scheduled_weekday_pause_is_not_a_stall():
    assert render(REASON, stall_19_dec(), when=FRI_1900) == ""


def test_after_pause_ends_is_a_stall_again():
    assert render(REASON, stall_19_dec(), when=FRI_2230) == "below_limit"


def test_just_before_pause_is_a_stall():
    assert render(REASON, stall_19_dec(), when=FRI_1759) == "below_limit"


def test_weekend_evening_has_no_pause():
    assert render(REASON, stall_19_dec(), when=(2026, 12, 19, 19, 0)) == "below_limit"


@pytest.mark.parametrize("when", [SAT_1350, FRI_1900])
def test_negotiating_hang_alerts_any_time(when):
    # The post-outage hang (2026-12-15): stuck "negotiating"; needs a breaker cycle.
    reason = render(REASON, {**stall_19_dec(), **wall(status="negotiating")}, when=when)
    assert reason == "charger_negotiating"


def test_negotiating_message_points_at_the_breaker():
    assert "breaker cycle" in render(MESSAGE, {**stall_19_dec(), **wall(status="negotiating")})


def test_charger_error_alerts():
    assert render(REASON, {**stall_19_dec(), **wall(status="error")}) == "charger_error"


def test_fleet_unknown_and_no_energy_is_never_started():
    states = {**wall(session_kwh="0.0"), **fleet_unknown("jim_s_tesla"), **fleet_unknown("irina_s_tesla")}
    assert render(REASON, states) == "never_started"
    assert "Tesla isn't reporting its charge level" in render(MESSAGE, states)


def test_fleet_unknown_but_energy_flowed_is_not_flagged():
    # Can't tell "finished" from "stopped early" without Fleet, so stay quiet.
    states = {**wall(session_kwh="3.2"), **fleet_unknown("jim_s_tesla"), **fleet_unknown("irina_s_tesla")}
    assert render(REASON, states) == ""


def test_fleet_unknown_and_no_session_reading_is_not_flagged():
    states = {**wall(session_kwh="unavailable"), **fleet_unknown("jim_s_tesla"), **fleet_unknown("irina_s_tesla")}
    assert render(REASON, states) == ""


def test_never_started_is_also_paused_by_the_schedule():
    states = {**wall(session_kwh="0.0"), **fleet_unknown("jim_s_tesla"), **fleet_unknown("irina_s_tesla")}
    assert render(REASON, states, when=FRI_1900) == ""


# --- ev_session_full: a car plugged in already full ------------------------------

SESSION_FULL = "{% from 'ev_charging.jinja' import ev_session_full %}{{ ev_session_full(previous) | trim }}"
WED_0130 = (2026, 12, 23, 1, 30)


FULL = "binary_sensor.ev_session_full"
STALLED = "binary_sensor.ev_charging_stalled"
JIM_AWAY = car("jim_s_tesla", cable="off", charging="disconnected", level="71")
IRINA_FULL = {**wall(), **JIM_AWAY, **car("irina_s_tesla", charging="complete", level="80")}
IRINA_DROPOUT = {**wall(), **JIM_AWAY, **car("irina_s_tesla", cable="unknown", charging="complete", limit="unknown")}
IRINA_ASLEEP = {**wall(), **JIM_AWAY, **fleet_unknown("irina_s_tesla")}
UNPLUGGED = {**IRINA_ASLEEP, **wall(status="not_connected", connected="off")}


def run_package(tmp_path, steps: list[dict[str, str]]) -> list[tuple[str, str]]:
    """Start a real HA with the package's template sensors, and return
    (session full, stalled) after startup on steps[0] and after each later
    step. Calling it again with the same tmp_path is an HA restart: HA reloads
    what it saved on stopping."""
    shutil.copytree(HA_CONFIG / "custom_templates", tmp_path / "custom_templates", dirs_exist_ok=True)

    async def _run() -> list[tuple[str, str]]:
        hass = HomeAssistant(str(tmp_path))
        hass.config_entries = ConfigEntries(hass, {})
        loader.async_setup(hass)
        await hass.config.async_set_time_zone(TZ)
        fixed = datetime(*WED_0130, tzinfo=dt_util.get_default_time_zone())
        try:
            await async_load_base_functionality(hass)
            for entity_id, state in steps[0].items():
                hass.states.async_set(entity_id, state)
            with patch("homeassistant.util.dt.now", return_value=fixed):
                assert await async_setup_component(hass, "template", {"template": package()["template"]})
                await hass.async_start()
                seen = []
                for step in steps:
                    for entity_id, state in step.items():
                        hass.states.async_set(entity_id, state)
                    await hass.async_block_till_done()
                    seen.append((hass.states.get(FULL).state, hass.states.get(STALLED).state))
                return seen
        finally:
            await hass.async_stop(force=True)

    return asyncio.run(_run())


def test_real_23_dec_full_car_then_fleet_unknown_is_not_a_stall(tmp_path):
    """Irina's car, plugged in full at 20:04 on Dec 22: Fleet said "complete",
    then its cable went "unknown" at 01:30 and the alert fired."""
    assert run_package(tmp_path, [IRINA_FULL, IRINA_DROPOUT, IRINA_ASLEEP]) == [("on", "off")] * 3


def test_full_car_is_remembered_across_an_ha_restart(tmp_path):
    # 2026-12-23 06:49: HA restarted while the full car slept, and the alert came back.
    assert run_package(tmp_path, [IRINA_FULL]) == [("on", "off")]
    assert run_package(tmp_path, [IRINA_ASLEEP]) == [("on", "off")]


def test_silence_without_ever_hearing_complete_still_alerts(tmp_path):
    assert run_package(tmp_path, [IRINA_ASLEEP]) == [("off", "on")]


def test_unplug_forgets_the_full_car(tmp_path):
    assert run_package(tmp_path, [IRINA_FULL, UNPLUGGED, IRINA_ASLEEP]) == [("on", "off"), ("off", "off"), ("off", "on")]


def test_unplug_while_ha_was_down_forgets_the_full_car(tmp_path):
    assert run_package(tmp_path, [IRINA_FULL]) == [("on", "off")]
    assert run_package(tmp_path, [UNPLUGGED, IRINA_ASLEEP]) == [("off", "off"), ("off", "on")]


def test_session_full_does_not_hide_a_known_shortfall_or_a_stuck_charger():
    full = {FULL: "on"}
    assert render(REASON, {**stall_19_dec(), **full}) == "below_limit"
    assert render(REASON, {**stall_19_dec(), **wall(status="negotiating"), **full}) == "charger_negotiating"


@pytest.mark.parametrize("connected", ["unknown", "unavailable"])
@pytest.mark.parametrize("previous,expected", [("on", "true"), ("off", "false"), ("unknown", "false")])
def test_session_full_survives_wall_connector_dropouts(connected, previous, expected):
    states = {**wall(status=connected, connected=connected), **fleet_unknown("irina_s_tesla")}
    assert render(SESSION_FULL, states, variables={"previous": previous}) == expected


# --- ev_plugged_car -----------------------------------------------------------


def test_plugged_car_is_the_one_with_its_cable_in():
    assert render(PLUGGED, stall_19_dec()) == "jim_s_tesla"


def test_plugged_car_is_unknown_when_both_cables_say_in():
    states = {**car("jim_s_tesla"), **car("irina_s_tesla")}
    assert render(PLUGGED, states) == ""


def test_cable_on_but_disconnected_state_does_not_count():
    states = {**car("jim_s_tesla", charging="disconnected"), **car("irina_s_tesla", cable="off")}
    assert render(PLUGGED, states) == ""


def test_ambiguous_car_falls_back_to_session_energy():
    states = {**wall(session_kwh="0.0"), **car("jim_s_tesla"), **car("irina_s_tesla")}
    assert render(REASON, states) == "never_started"


# --- ev_limit_low -------------------------------------------------------------


def limit_low(limit: str, previous: str = "off") -> str:
    return render(
        "{% from 'ev_charging.jinja' import ev_limit_low %}{{ ev_limit_low('irina_s_tesla', previous) | trim }}",
        car("irina_s_tesla", limit=limit),
        variables={"previous": previous},
    )


def test_real_50_pct_limit_is_low():
    assert limit_low("50") == "true"


def test_usual_80_pct_limit_is_not_low():
    assert limit_low("80") == "false"


def test_road_trip_100_pct_limit_is_not_low():
    assert limit_low("100") == "false"


def test_threshold_boundary():
    assert limit_low("70") == "false"
    assert limit_low("69") == "true"


@pytest.mark.parametrize("previous,expected", [("on", "true"), ("off", "false"), ("unknown", "false")])
def test_unknown_limit_holds_previous_state(previous, expected):
    # Irina's Fleet entities read "unknown" from 2026-12-19 15:08 on.
    assert limit_low("unknown", previous) == expected


def test_limit_low_message_with_and_without_a_reading():
    tpl = "{% from 'ev_charging.jinja' import ev_limit_low_message %}{{ ev_limit_low_message('irina_s_tesla') | trim }}"
    assert render(tpl, car("irina_s_tesla", limit="50")).startswith("Irina's Tesla's charge limit has been 50% for 30 minutes")
    assert "has been below 70% for 30 minutes" in render(tpl, car("irina_s_tesla", limit="unknown"))


@pytest.mark.parametrize("key,label", [("jim_s_tesla", "Jim's Tesla"), ("irina_s_tesla", "Irina's Tesla"), ("other", "A car")])
def test_car_label(key, label):
    tpl = "{% from 'ev_charging.jinja' import ev_car_label %}{{ ev_car_label(key) | trim }}"
    assert render(tpl, {}, variables={"key": key}) == label


# --- the package that wires it up ----------------------------------------------


def package() -> dict:
    return load_yaml(str(HA_CONFIG / "packages" / "ev_charging.yaml"))


def package_sensors() -> list[dict]:
    return [sensor for block in package()["template"] for sensor in block["binary_sensor"]]


def test_package_templates_render_against_the_19_dec_states():
    """Every template in the package's sensors renders, with the expected values."""
    sensors = {s["unique_id"]: s for s in package_sensors()}
    stalled = sensors["ev_charging_stalled"]
    assert render(stalled["state"], stall_19_dec()) == "True"
    assert render(stalled["attributes"]["reason"], stall_19_dec()) == "below_limit"
    # The home dashboard's strip names the car from this attribute.
    assert render(stalled["attributes"]["car"], stall_19_dec()) == "jim_s_tesla"
    irina = sensors["irina_s_tesla_charge_limit_low"]["state"].replace("this.state", "'off'")
    assert render(irina, car("irina_s_tesla", limit="50")) == "true"


def test_package_automations_notify_with_the_expected_holds():
    autos = {a["id"]: a for a in package()["automation"]}
    stalled = autos["ev_charging_stalled_notify"]
    assert stalled["triggers"][0]["entity_id"] == "binary_sensor.ev_charging_stalled"
    assert stalled["triggers"][0]["for"] == "00:20:00"
    low = autos["ev_charge_limit_low_notify"]
    assert low["triggers"][0]["for"] == "00:30:00"
    assert set(low["triggers"][0]["entity_id"]) == {
        "binary_sensor.jim_s_tesla_charge_limit_low",
        "binary_sensor.irina_s_tesla_charge_limit_low",
    }
    for auto in autos.values():
        assert auto["actions"][-1]["action"] == "notify.mobile_app_jmr_iphone_14"


def test_limit_message_car_key_variable_matches_the_sensor_naming():
    low = {a["id"]: a for a in package()["automation"]}["ev_charge_limit_low_notify"]
    tpl = low["actions"][0]["variables"]["car_key"]
    assert render(tpl, {}, variables={"trigger": {"entity_id": "binary_sensor.irina_s_tesla_charge_limit_low"}}) == "irina_s_tesla"


def test_low_limit_threshold_matches_the_cars_page():
    jinja = (HA_CONFIG / "custom_templates" / "ev_charging.jinja").read_text()
    jinja_value = int(re.search(r"set EV_LOW_LIMIT_PCT = (\d+)", jinja).group(1))
    render_py = (HA_CONFIG.parent / "cars_dashboard" / "render.py").read_text()
    py_value = int(re.search(r"^LOW_CHARGE_LIMIT_PCT = (\d+)", render_py, re.M).group(1))
    assert jinja_value == py_value


def test_home_dashboard_holds_match_the_automations():
    """The dashboard strip waits as long as the phone notifications do, so
    the two agree (home_dashboard/ev_alerts.py STALLED_HOLD, LIMIT_LOW_HOLD)."""
    source = (HA_CONFIG.parent / "home_dashboard" / "ev_alerts.py").read_text()

    def minutes(name: str) -> int:
        return int(re.search(rf"^{name} = timedelta\(minutes=(\d+)\)", source, re.M).group(1))

    holds = {a["id"]: a["triggers"][0]["for"] for a in package()["automation"]}
    assert holds["ev_charging_stalled_notify"] == f"00:{minutes('STALLED_HOLD'):02d}:00"
    assert holds["ev_charge_limit_low_notify"] == f"00:{minutes('LIMIT_LOW_HOLD'):02d}:00"
