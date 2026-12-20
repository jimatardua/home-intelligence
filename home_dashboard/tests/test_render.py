"""Tests for render.py -- manifest.json content and the PWA head tags.

No test file existed yet for render.py; render_manifest_json() is a good
first candidate since it's pure (no ctx, no I/O). render_html() gets one
smoke test for the new PWA meta/link tags -- the rest of render_html's
existing behavior (layout, data binding) has no prior test coverage either
and is out of scope for this change.
"""

from __future__ import annotations

from site_shared import favicon

import json
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from home_dashboard.render import (
    BG_COLOR,
    DashboardContext,
    _gas_tile_dict,
    render_data_json,
    render_html,
    render_manifest_json,
)

from utilities_dashboard.summary import GasNow
from site_shared.battery import STATUS_LOW, STATUS_NOT_REPORTING, STATUS_OK, BatteryStatus
from tire_rotation.rotations import SEVERITY_CAUTION, SEVERITY_WARN

TZ = ZoneInfo("America/Denver")


def _minimal_context() -> DashboardContext:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=TZ)
    return DashboardContext(
        generated_at=now,
        outdoor_temp_f=82.0,
        outdoor_humidity_pct=30.0,
        condition="sunny",
        indoor_temp_f=75.0,
        indoor_humidity_pct=40.0,
        hvac_mode="cool",
        hvac_action="idle",
        setpoint_f=76.0,
        setpoint_low_f=None,
        setpoint_high_f=None,
        sunrise=now,
        sunset=now,
        usage_today_ac_kwh=1.0,
        usage_today_ev_kwh=0.0,
    )


def test_data_json_includes_carport_temp_f_when_present():
    ctx = replace(_minimal_context(), carport_temp_f=78.0)
    data = json.loads(render_data_json(ctx))
    assert data["carport_temp_f"] == 78.0


def test_data_json_carport_temp_f_defaults_to_none():
    data = json.loads(render_data_json(_minimal_context()))
    assert data["carport_temp_f"] is None


def test_render_html_includes_carport_temp_placeholder_element():
    # The hero annotation is a static, always-present container populated
    # client-side by applyData() -- present/empty regardless of value.
    html = render_html(_minimal_context())
    assert 'id="carport-temp"' in html


def test_manifest_is_valid_json_with_expected_keys():
    manifest = json.loads(render_manifest_json())
    assert manifest["name"] == "Home"
    assert manifest["short_name"] == "Home"
    assert manifest["display"] == "standalone"
    assert manifest["orientation"] == "landscape"
    assert manifest["background_color"] == BG_COLOR
    assert manifest["theme_color"] == BG_COLOR


def test_manifest_colors_match_render_html_shared_constant():
    # Catches a future CSS edit that changes the page's background without
    # updating the constant the manifest also reads from.
    manifest = json.loads(render_manifest_json())
    assert manifest["background_color"] == BG_COLOR
    assert f"--bg:{BG_COLOR}" in render_html(_minimal_context())


def test_manifest_icons_reference_expected_files():
    manifest = json.loads(render_manifest_json())
    icons = {(icon["src"], icon["sizes"]) for icon in manifest["icons"]}
    assert ("apple-touch-icon.png", "180x180") in icons
    assert ("icon-512.png", "512x512") in icons
    for icon in manifest["icons"]:
        assert icon["type"] == "image/png"


def test_manifest_start_url_is_relative_but_scope_is_site_wide():
    # start_url stays relative -- must stay correct regardless of nginx's
    # /dashboard/ mount path, same reasoning as the client's relative
    # fetch('data.json') -- it only needs to resolve to somewhere *within*
    # scope, not equal to it. scope is "/" (not the old self-only "."), so
    # Chrome/Android's installed-PWA shell doesn't kick a user out to a
    # Custom Tab when the shared nav (site_shared.nav) links from an
    # installed home_dashboard to /cigars/ or /energy-report/.
    manifest = json.loads(render_manifest_json())
    assert manifest["start_url"] == "."
    assert manifest["scope"] == "/"


def test_render_html_includes_pwa_head_tags():
    html = render_html(_minimal_context())
    assert '<link rel="manifest" href="manifest.json">' in html
    assert '<link rel="apple-touch-icon" href="apple-touch-icon.png">' in html
    assert '<meta name="apple-mobile-web-app-capable" content="yes">' in html
    assert '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">' in html
    assert '<meta name="apple-mobile-web-app-title" content="Home">' in html
    assert f'<meta name="theme-color" content="{BG_COLOR}">' in html


def test_render_html_viewport_has_viewport_fit_cover():
    # Required for env(safe-area-inset-*) to resolve to anything but 0.
    html = render_html(_minimal_context())
    assert "viewport-fit=cover" in html


def _button_up_flag(ctx: DashboardContext) -> bool:
    return json.loads(render_data_json(ctx))["should_button_up_house"]


def test_button_up_house_true_when_ac_off_and_outside_warmer():
    ctx = replace(_minimal_context(), hvac_mode="off", outdoor_temp_f=80.0, indoor_temp_f=75.0)
    assert _button_up_flag(ctx) is True


def test_button_up_house_false_when_ac_running():
    # Same temperatures as above, but the A/C is actually on -- this is the
    # "cool mode with a wide setpoint, waiting to kick in" situation, not
    # the "windows open" situation the flag is meant to catch.
    ctx = replace(_minimal_context(), hvac_mode="cool", outdoor_temp_f=80.0, indoor_temp_f=75.0)
    assert _button_up_flag(ctx) is False


def test_button_up_house_false_when_outside_cooler():
    ctx = replace(_minimal_context(), hvac_mode="off", outdoor_temp_f=70.0, indoor_temp_f=75.0)
    assert _button_up_flag(ctx) is False


def test_button_up_house_false_within_margin():
    # Outside is nominally warmer, but only by less than BUTTON_UP_MARGIN_F --
    # within ordinary sensor noise, shouldn't flip the flag on.
    ctx = replace(_minimal_context(), hvac_mode="off", outdoor_temp_f=75.5, indoor_temp_f=75.0)
    assert _button_up_flag(ctx) is False


def test_button_up_house_false_when_temps_missing():
    ctx = replace(_minimal_context(), hvac_mode="off", outdoor_temp_f=None, indoor_temp_f=75.0)
    assert _button_up_flag(ctx) is False
    ctx = replace(_minimal_context(), hvac_mode="off", outdoor_temp_f=80.0, indoor_temp_f=None)
    assert _button_up_flag(ctx) is False


def test_render_html_indoor_temp_gets_warn_class_toggle_in_script():
    # Smoke test that the client-side wiring (class toggle + fallback
    # message) made it into the rendered page at all.
    html = render_html(_minimal_context())
    assert "should_button_up_house" in html
    assert "Outside is warmer<br>Button up the house" in html


def test_render_html_includes_shared_nav_links_no_toggle():
    # No manual theme override anywhere -- the site always follows the OS.
    html = render_html(_minimal_context())

    assert 'href="/dashboard/" class="active"' in html
    assert 'href="/cigars/"' in html
    assert 'href="/energy-report/"' in html
    assert 'id="theme-toggle"' not in html
    assert "data-theme-choice" not in html


def test_render_html_includes_swipe_nav():
    html = render_html(_minimal_context())

    assert "prevHref = null" in html
    assert 'nextHref = "/cigars/"' in html


def test_render_html_includes_shared_theme_css():
    html = render_html(_minimal_context())

    assert "@media (prefers-color-scheme: dark)" in html
    assert ':root[data-theme="dark"]' in html


def test_render_html_includes_theme_watch_script_for_os_scheme_changes():
    # No manual toggle, but the kiosk stays open for days -- the OS scheme
    # can still change (e.g. an iOS dark-mode schedule) and the sparkline's
    # gridline/label colors (SVG markup, not pure CSS) need to follow.
    html = render_html(_minimal_context())

    assert "matchMedia" in html
    assert "themechange" in html
    assert "let lastHistory = null;" in html


# --- Battery strip -----------------------------------------------------------


def _batteries(drybox: BatteryStatus) -> list[BatteryStatus]:
    return [
        BatteryStatus("Outdoor", 100.0, STATUS_OK),
        BatteryStatus("Wineador", 83.0, STATUS_OK),
        drybox,
        BatteryStatus("Desk", 77.0, STATUS_OK),
    ]


def test_data_json_lists_batteries_in_display_order_with_no_alert_when_all_ok():
    ctx = replace(_minimal_context(), batteries=_batteries(BatteryStatus("Drybox", 100.0, STATUS_OK)))

    data = json.loads(render_data_json(ctx))

    assert [b["label"] for b in data["batteries"]] == ["Outdoor", "Wineador", "Drybox", "Desk"]
    assert data["batteries"][1] == {"label": "Wineador", "pct": 83.0, "status": "ok"}
    assert data["battery_alert"] is None


def test_data_json_low_battery_alert_names_the_sensor():
    ctx = replace(_minimal_context(), batteries=_batteries(BatteryStatus("Drybox", 17.0, STATUS_LOW)))

    data = json.loads(render_data_json(ctx))

    assert data["batteries"][2] == {"label": "Drybox", "pct": 17.0, "status": "low"}
    assert data["battery_alert"] == {"severity": "low", "text": "Replace Drybox batteries"}


def test_data_json_dead_sensor_alert_has_no_stale_percentage():
    ctx = replace(_minimal_context(), batteries=_batteries(BatteryStatus("Drybox", None, STATUS_NOT_REPORTING)))

    data = json.loads(render_data_json(ctx))

    assert data["batteries"][2] == {"label": "Drybox", "pct": None, "status": "not_reporting"}
    assert data["battery_alert"] == {"severity": "not_reporting", "text": "Drybox sensor not reporting"}


def test_data_json_with_no_batteries_at_all_is_an_empty_strip_not_an_error():
    data = json.loads(render_data_json(_minimal_context()))

    assert data["batteries"] == []
    assert data["battery_alert"] is None


def test_data_json_tire_alert_and_buttons_are_empty_by_default():
    data = json.loads(render_data_json(_minimal_context()))
    assert data["tire_alert"] is None
    assert data["tire_buttons"] == []


def test_data_json_carries_tire_buttons_and_alert_beside_the_battery_alert():
    button = {"car": "irina", "label": "Irina's Tesla", "severity": SEVERITY_CAUTION, "sub": "420 mi to go", "odometer_mi": 39032.0}
    ctx = replace(
        _minimal_context(),
        batteries=[BatteryStatus("Drybox", 17.0, STATUS_LOW)],
        tire_alert=(SEVERITY_WARN, "Tire rotation log unreadable"),
        tire_buttons=[button],
    )

    data = json.loads(render_data_json(ctx))

    assert data["tire_buttons"] == [button]
    assert data["tire_alert"] == {"severity": SEVERITY_WARN, "text": "Tire rotation log unreadable"}
    assert data["battery_alert"] == {"severity": "low", "text": "Replace Drybox batteries"}


def test_html_has_tire_buttons_with_both_colors_and_a_two_tap_post():
    html = render_html(_minimal_context())

    assert f".tire-btn.{SEVERITY_CAUTION}" in html
    assert f".tire-btn.{SEVERITY_WARN}" in html
    assert f".tire-msg.{SEVERITY_WARN}" in html
    assert "Tap again to log" in html
    assert "'/control/api/tire-rotation/' + encodeURIComponent(b.car), {{method: 'POST'}}".replace("{{", "{").replace("}}", "}") in html
    assert "renderStrip(d.batteries, d.battery_alert, d.tire_alert, d.tire_buttons, d.ev_alerts)" in html


def test_data_json_ev_alerts_are_empty_by_default():
    assert json.loads(render_data_json(_minimal_context()))["ev_alerts"] == []


def test_data_json_carries_ev_alerts_in_order():
    ctx = replace(
        _minimal_context(),
        ev_alerts=[
            (SEVERITY_WARN, "Jim's Tesla plugged in but not charging"),
            (SEVERITY_CAUTION, "Irina's Tesla charge limit 50% (usually 80%)"),
        ],
    )

    assert json.loads(render_data_json(ctx))["ev_alerts"] == [
        {"severity": SEVERITY_WARN, "text": "Jim's Tesla plugged in but not charging"},
        {"severity": SEVERITY_CAUTION, "text": "Irina's Tesla charge limit 50% (usually 80%)"},
    ]


def test_html_styles_ev_alerts_in_both_colors_before_the_other_messages():
    html = render_html(_minimal_context())

    assert f".ev-msg.{SEVERITY_WARN}{{color:var(--warn)}}" in html
    assert f".ev-msg.{SEVERITY_CAUTION}{{color:var(--caution)}}" in html
    assert "(evAlerts || []).map(a => ['ev-msg', a])" in html
    assert html.index("['ev-msg', a]") < html.index("['battery-msg', batteryAlert]")


def test_html_has_the_battery_strip_and_styles_for_both_alert_states():
    html = render_html(_minimal_context())

    assert 'id="battery-strip"' in html
    # The CSS class names are the status strings themselves, so the page
    # can't drift from site_shared.battery's vocabulary.
    assert f".battery-item.{STATUS_LOW}" in html
    assert f".battery-item.{STATUS_NOT_REPORTING}" in html
    assert "var(--caution)" in html
    # The old lone, unlabeled outdoor readout is gone, not left alongside.
    assert "battery-corner" not in html
    assert "outdoor_battery_pct" not in html


def test_render_html_links_the_shared_favicon():
    html = render_html(_minimal_context())

    assert 'rel="icon"' in html
    assert favicon.render_favicon_links() in html


def test_render_html_has_exactly_one_apple_touch_icon_link():
    # The shared favicon tags must not add a second touch icon on top of
    # home_dashboard's own PWA one.
    assert render_html(_minimal_context()).count('rel="apple-touch-icon"') == 1


# --- gas tile --------------------------------------------------------------------


def _gas(**overrides) -> GasNow:
    values = dict(today_ccf=1.234, today_partial=False, today_dollars=1.28, flow_ft3_per_hour=42.4,
                  level="ok", problem=None)
    values.update(overrides)
    return GasNow(**values)


def test_gas_tile_shows_today_cost_and_flow():
    assert _gas_tile_dict(_gas()) == {"value": "1.23 CCF", "sub": "$1.28 · flowing 42 ft³/h", "warn": False}


def test_gas_tile_says_not_flowing_below_one_cubic_foot_an_hour():
    assert _gas_tile_dict(_gas(flow_ft3_per_hour=0.0))["sub"] == "$1.28 · not flowing now"


def test_gas_tile_marks_a_partial_day():
    assert _gas_tile_dict(_gas(today_partial=True))["sub"].startswith("$1.28 since data began")


def test_gas_tile_omits_unknown_parts():
    assert _gas_tile_dict(_gas(today_dollars=None, flow_ft3_per_hour=None))["sub"] == ""


def test_gas_tile_warns_when_stale_or_broken():
    for gas in (_gas(level="stale"), _gas(level="no-data", today_ccf=None), _gas(problem="stuck")):
        tile = _gas_tile_dict(gas)
        assert tile["warn"]
        assert tile["sub"] == "Gas meter not reporting"


def test_gas_tile_without_a_reading():
    assert _gas_tile_dict(None) == {"value": "--", "sub": "", "warn": False}


def test_html_has_four_cards_including_gas():
    html = render_html(replace(_minimal_context(), gas=_gas()))

    assert 'id="gas-value"' in html
    assert "grid-template-columns:repeat(4,1fr)" in html
    assert '"value": "1.23 CCF"' in html
