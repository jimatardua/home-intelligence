"""Tests for summary.py, render.py and generate_dashboard.py: the whole page
from a small recorder, and how each value is worded."""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import replace
from datetime import date

import pytest

from cars_dashboard import generate_dashboard
from cars_dashboard.charging import WALL_ENERGY, CarPeriod, PeriodSummary, WallConnectorNow
from cars_dashboard.fleet import read_car_status
from cars_dashboard.render import (
    awake_text,
    charging_text,
    closed_line,
    data_dict,
    fmt_when,
    location_text,
    period_dict,
    render_data_json,
    render_html,
    tires_line,
    wall_dict,
)
from cars_dashboard.summary import build_page
from tire_rotation.rotations import CarRotationStatus
from utilities_dashboard.summary import ELECTRICITY_STATISTIC
from utilities_dashboard.tests.conftest import create_schema

from .conftest import IRINA, JIM, NOW, local, parked_car, write_counter


@pytest.fixture
def tire_log(tmp_path):
    path = tmp_path / "tire_rotations.json"
    path.write_text(json.dumps({"rotations": [
        {"car": "jim", "date": "2026-12-11", "odometer_mi": 7320.3},
        {"car": "irina", "date": "2026-12-11", "odometer_mi": 33202.0},
    ]}))
    return path


def _house(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    parked_car(recorder, IRINA, local(2026, 12, 11, 9), sensor__charging="charging", binary_sensor__status="on")
    for car, odo, level, rng in ((JIM, 7331.8, 66, 207.0), (IRINA, 33203.8, 78, 230.7)):
        recorder.state(car.car.odometer_entity, str(odo), local(2026, 12, 11, 9))
        recorder.state(car.entity("sensor", "battery_level"), str(level), local(2026, 12, 11, 9))
        recorder.state(car.entity("sensor", "battery_range"), str(rng), local(2026, 12, 11, 9))
    write_counter(recorder, IRINA, local(2026, 12, 10, 18), [0.0, 1.2, 2.4, 3.6])
    write_counter(recorder, JIM, local(2026, 11, 20, 18), [0.0, 1.2, 2.4])
    recorder.hourly(ELECTRICITY_STATISTIC, local(2026, 12, 1), [(None, 30.0 * (i + 1)) for i in range(24)])
    recorder.hourly(ELECTRICITY_STATISTIC, local(2026, 11, 1), [(None, 30.0 * (i + 1)) for i in range(24)])
    recorder.state(WALL_ENERGY, "5981.0", local(2026, 12, 11, 14))


# --- the whole page ---------------------------------------------------------------


def test_build_page_end_to_end(recorder, tire_log):
    _house(recorder)
    page = build_page(recorder.conn, NOW, tire_log)

    assert [s.car.key for s in page.statuses] == ["jim", "irina"]
    assert page.statuses[0].tires.status == "ok"
    assert not page.tire_log_error
    assert page.this_month.label == "December so far"
    assert page.last_month.label == "November"
    assert page.this_month.cars["irina"].battery_kwh == pytest.approx(3.6)
    assert page.last_month.cars["jim"].battery_kwh == pytest.approx(2.4)
    assert page.this_month.cost is not None and page.this_month.cost > 0
    assert len(page.daily) == 30 and page.daily[-1].day == date(2026, 12, 11)
    assert page.wall.car_label is None  # the Wall Connector's own status isn't recorded here
    assert page.first_metered is None

    d = json.loads(render_data_json(page))
    assert d["cars"][1]["charging"] == "Charging \u00b7 3.6 kWh added"
    assert d["months"][0]["rows"][-1]["label"] == "Both cars"
    html = render_html(page)
    assert "<title>Cars</title>" in html
    assert 'href="/cars/"' in html
    assert "--car-irina:#00b894" in html


def test_build_page_with_a_damaged_tire_log(recorder, tmp_path):
    bad = tmp_path / "tire_rotations.json"
    bad.write_text("{not json")
    page = build_page(recorder.conn, NOW, bad)
    assert page.tire_log_error
    assert data_dict(page)["cars"][0]["tires"] == {"text": "Tire log unreadable", "level": "warn"}


def test_build_page_with_an_empty_recorder(recorder, tmp_path):
    page = build_page(recorder.conn, NOW, tmp_path / "missing.json")
    d = data_dict(page)
    assert d["cars"][0]["battery"] == "--"
    assert d["wall"]["headline"] == "Wall Connector not responding"
    assert d["health"][0]["headline"] == "No readings yet"
    assert d["drain"][0]["headline"] == "No qualifying nights yet"
    assert d["efficiency"]["note"].startswith("Starts after")


def test_html_escapes_a_closing_script_tag(recorder, tire_log):
    page = build_page(recorder.conn, NOW, tire_log)
    car = replace(page.cars[0], car=replace(page.cars[0].car, label="</script><b>"))
    html = render_html(replace(page, cars=(car, page.cars[1])))
    assert "</script><b>" not in html


def test_generate_dashboard_writes_the_page(tmp_path, monkeypatch, tire_log):
    db = tmp_path / "recorder.db"
    conn = sqlite3.connect(db)
    create_schema(conn)
    conn.commit()
    conn.close()
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(sys, "argv", ["generate_dashboard", "--db-path", str(db), "--output-dir", str(out),
                                      "--tire-log", str(tire_log)])
    assert generate_dashboard.main() == 0
    assert (out / "index.html").read_text().startswith("<!DOCTYPE html>")
    assert json.loads((out / "data.json").read_text())["cars"]


# --- wording ------------------------------------------------------------------------


def test_fmt_when():
    assert fmt_when(local(2026, 12, 11, 14, 9), NOW) == "2:09 PM"
    assert fmt_when(local(2026, 12, 9, 21, 30), NOW) == "Dec 9, 9:30 PM"


def test_awake_location_and_charging_text(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    s = read_car_status(recorder.conn, JIM, NOW, None)
    assert awake_text(s, NOW) == "Asleep since 9:00 AM"
    assert charging_text(s) == "Unplugged"
    assert location_text("Carport") == "In the carport"
    assert location_text("not_home") == "Away"
    assert location_text("work_lot") == "Work Lot"
    assert location_text(None) == "Location unknown"
    assert charging_text(replace(s, charging="charging", charger_kw=7.0, session_kwh=11.12)) == \
        "Charging · 7.0 kW · 11.1 kWh added"
    assert charging_text(replace(s, charging="new_state")) == "New state"


def test_closed_line(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    s = read_car_status(recorder.conn, JIM, NOW, None)
    assert closed_line(s) == {"text": "Locked, everything closed", "level": "ok"}
    assert closed_line(replace(s, open_items=("Unlocked", "Frunk open")))["level"] == "warn"
    assert closed_line(replace(s, unknown_items=("Door open",)))["level"] == "muted"


@pytest.mark.parametrize("status,remaining,text,level", [
    ("ok", 6238.4, "Tires: 6,238 mi to next rotation", "ok"),
    ("due_soon", 312.0, "Tires: 312 mi to next rotation", "caution"),
    ("overdue", -120.0, "Tires: rotation 120 mi overdue", "warn"),
    ("not_logged", None, "Tires: no rotation logged", "warn"),
    ("log_mismatch", None, "Tires: check the rotation log", "warn"),
    ("no_odometer", None, "Tires: no odometer reading yet", "muted"),
])
def test_tires_line(recorder, status, remaining, text, level):
    s = read_car_status(recorder.conn, JIM, NOW, CarRotationStatus("Jim's Tesla", status, miles_remaining=remaining))
    assert tires_line(s, log_error=False) == {"text": text, "level": level}


def _wall(**kw):
    base = dict(responding=True, status="not_connected", vehicle_connected=False, contactor_closed_at=None,
                session_kwh=None, lifetime_kwh=5981.0, voltage=231.0, handle_temp_f=48.9, car_label=None)
    return WallConnectorNow(**{**base, **kw})


def test_wall_dict_states():
    idle = wall_dict(_wall(), NOW)
    assert (idle["headline"], idle["sub"], idle["level"]) == ("Nothing plugged in", "Nothing plugged in", "muted")
    assert idle["lines"][0] == {"label": "Delivered since installed", "value": "5,981 kWh"}

    charging = wall_dict(_wall(status="charging", vehicle_connected=True, car_label="Irina's Tesla",
                               contactor_closed_at=local(2026, 12, 11, 13, 5), session_kwh=12.3), NOW)
    assert charging["headline"] == "Charging Irina's Tesla"
    assert charging["sub"] == "12 kWh this session · delivering since 1:05 PM"

    plugged = wall_dict(_wall(status="charging_finished", vehicle_connected=True, car_label="Jim's Tesla"), NOW)
    assert (plugged["headline"], plugged["sub"]) == ("Jim's Tesla plugged in", "Charge finished")

    down = wall_dict(_wall(responding=False, voltage=None, handle_temp_f=None), NOW)
    assert down["level"] == "warn" and down["headline"] == "Wall Connector not responding"
    assert wall_dict(_wall(status="error"), NOW)["level"] == "warn"


def test_period_dict_hides_cost_per_mile_under_100_miles(recorder, tire_log):
    page = build_page(recorder.conn, NOW, tire_log)
    period = PeriodSummary(
        label="November", start=local(2026, 11, 1), end=local(2026, 12, 1),
        cars={
            "jim": CarPeriod(kwh=125.0, metered_kwh=0.0, battery_kwh=112.5, miles=450.0, miles_from=None, cost=13.27),
            "irina": CarPeriod(kwh=180.0, metered_kwh=180.0, battery_kwh=167.4, miles=42.0,
                               miles_from=date(2026, 11, 11), cost=19.16),
        },
        unattributed_kwh=0.0, cost=32.43,
    )
    rows = period_dict(period, page)["rows"]
    assert rows[0]["per_mile"] == "2.9¢/mi" and rows[0]["efficiency"] == "--"
    assert rows[1]["per_mile"] == "--" and rows[1]["efficiency"] == "93%"
    assert rows[1]["miles_note"] == "since Nov 11"
    assert rows[2] == {"key": None, "label": "Both cars", "miles": "492 mi", "miles_note": None,
                       "kwh": "305 kWh", "cost": "$32.43", "per_mile": "", "efficiency": ""}
