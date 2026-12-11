# Plan: Tire rotation alert on the home dashboard

Status: **approved by Jim 2026-12-11** ("build that"). Branch `feat/tire-rotation-alert`.
(The utilities-dashboard plan and its review are in git history: `git show v1.0.61:tasks/todo.md`.)

## Goal

Tell the household when either Tesla is due for a tire rotation, from the cars' real odometers, without a page of its own: one line in the home dashboard's bottom strip, beside the battery message.

## Facts this rests on (checked live 2026-12-11)

- `sensor.jim_s_tesla_odometer` / `sensor.irina_s_tesla_odometer` (tesla_fleet, `mi`, `total_increasing`). Disabled by default; enabled today. Irina's first reading 33,161.49 mi.
- They go `unknown` whenever Tesla Fleet reloads (the Wi-Fi-arrival automation does this regularly) and only update while the car is awake. A sleeping car isn't driving, so its last number stays correct.
- Recorder keeps **365 days** (`purge_keep_days: 365`), so the last real number is always in `states`.
- Rotations: Jim's Tesla 2026-12-10 (odometer not captured: sensor was off); Irina's Tesla 2026-12-11 (today, odometer from HA history once it's back).

## Design

- **`tire_rotation/` package** (pure logic + a small CLI), imported by `home_dashboard` like `site_shared`.
  - `CARS`: key → label + odometer entity. `ROTATION_INTERVAL_MI = 6250` (Tesla's Model Y guidance), `DUE_SOON_MI = 500`.
  - **Log file** `/opt/home-intelligence/data/tire_rotations.json`, outside every rsync'd package dir so no deploy can delete it. One entry per rotation: car, date, odometer, note.
  - `classify(...)` per car → `ok` / `due_soon` / `overdue` / `not_logged` / `no_odometer` / `log_mismatch` (odometer below the logged reading: a typo, never "negative miles").
  - `tire_alert_message(...)` → one `(severity, text)` or None, worst first, like `battery_alert_message`.
  - `python3 -m tire_rotation.log_rotation --car irina --date 2026-12-11 [--at HH:MM | --odometer N]`: odometer defaults to HA's last real reading at or before the given time, and prints when that reading was taken. Refuses a duplicate car+date unless `--replace`.
- **Dashboard**: `generate_dashboard` reads the log and odometers, `render` adds `tire_alert` to `data.json` and draws it in the strip. A missing log = nothing logged; an unreadable log shows "Tire rotation log unreadable", never silence.

## Steps

- [x] `energy_report/ha_recorder.py`: `get_last_numeric_value_at_or_before` (value + timestamp, skips gap states)
- [x] `tire_rotation/rotations.py`: cars, log load/save (atomic), classification, alert text
- [x] `tire_rotation/log_rotation.py`: CLI
- [x] `home_dashboard`: context field, data.json key, strip message + CSS
- [x] Tests for all of the above; full suite green
- [x] Docs: `docs/home-dashboard.md` section, `docs/tire-rotation.md`, deploy script, VERSION 1.0.62, CHANGELOG
- [x] Deploy `energy_report`, `tire_rotation`, `home_dashboard` to domus; verify the page live
- [x] Log Irina's rotation (CLI, 33,202.0 mi at the shop, 13:24) and Jim's (dashboard button, 7,320.3 mi)

## Failure modes and safeguards

| Risk | Safeguard |
|---|---|
| Odometer blank after a Fleet reload read as 0 mi | Use the last *numeric* state; gap states never count |
| Log typo (e.g. 3,316 instead of 33,161) gives "overdue by 29,000" or negative miles | `log_mismatch` when odometer < logged; CLI prints the reading it used and its timestamp |
| Deploy `rsync --delete` wipes the log | Log lives in `/opt/home-intelligence/data/`, outside every package dir |
| Corrupt or hand-edited JSON breaks the whole dashboard | Load errors become a visible strip message; the rest of the page renders |
| Rotation never logged → alert nags forever | That's intended: "not logged" is the prompt to log it, and logging is one command |

## Review

Deployed 2026-12-11 (`energy_report`, `tire_rotation`, `home_dashboard`); all package suites green (tire_rotation 40, home_dashboard 87, energy_report 152).

- Trial-ran the generator and CLI on domus in a temp dir against the real recorder before going live: Irina's lookup used her 11:04 reading; Jim's (no reading yet) was refused rather than logged as 0; a duplicate was refused.
- Live page at 1024×768 (the kitchen iPad): the first wording ("Log the last tire rotation for Jim's Tesla · Log the last tire rotation for Irina's Tesla") wrapped to two lines. Regrouped so each verb appears once ("Rotate tires: A 120 mi overdue · B in 300 mi"); the worst realistic case now fits one line, with a test guarding the length.
- `energy_report/generate_report.py` re-synced on deploy: an mtime difference only (content unchanged since v1.0.60); energy report cron still writing normally.
- Left: log both rotations (Irina's after today's shop visit; Jim's from its first odometer reading when it's home). Strip says "Log tire rotation: Jim's Tesla, Irina's Tesla" until then.

## Follow-up: buttons instead of text (2026-12-11, Jim's request)

Jim asked for a button per due car (title = car, sub-line = miles to go/overdue; yellow before due, red after) that records the current mileage when pressed and disappears. Decided with Jim: two taps to log (wall-mounted touch screen); a car with nothing logged counts as overdue (red, "No rotation logged" rather than an invented number).

- [x] `rotations.py`: `tire_buttons()`, `log_rotation_now()` (server re-checks the car is due), `record_rotation()` shared with the CLI; text alert now only for log problems
- [x] `control_panel/server.py`: `POST /control/api/tire-rotation/<car>` (404/409/500/503 as JSON)
- [x] `home_dashboard`: `tire_buttons` in data.json; `renderStrip()` draws buttons with the two-tap confirm and hides a logged car until data.json catches up
- [x] Tests (tire_rotation 47, control_panel 55, home_dashboard 87; every other suite unchanged and green), docs
- [x] Deploy (+ `systemctl restart control-panel`), verify on the live page: thermostat route still 200; public POST for an unknown car -> 404 JSON through ha-proxy; Jim's red "No rotation logged" button (odometer 7,320 mi) at 1024×768; first tap arms ("Tap again to log / 7,320 mi") and reverts after 5 s without writing the log
