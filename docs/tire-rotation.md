# Tire rotation buttons

When either Tesla is near, at or past its next tire rotation, a button for it appears in the home dashboard's bottom strip. Tapping it twice records the car's current odometer as the rotation, and the button disappears until the next one is due. There's no page for it: two cars and one number each don't need one. Added 2026-12-11 (v1.0.62).

## What it shows

| Car's state | In the strip |
|---|---|
| more than 500 mi to go | nothing |
| within 500 mi | **yellow** button: "Irina's Tesla" / "420 mi to go" |
| past due | **red** button: "Jim's Tesla" / "1,250 mi overdue" |
| no rotation logged | **red** button: "Jim's Tesla" / "No rotation logged" (no baseline, so no made-up number) |
| car hasn't reported an odometer yet | nothing (pressing would have nothing to record) |
| odometer below the logged reading | red text: "Check tire log: Jim's Tesla odometer below it" |
| log file damaged | red text: "Tire rotation log unreadable", and no buttons |

Up to two buttons, one per car, on the left of the strip; the battery readouts stay on the right.

### Pressing a button

1. **First tap** arms it: it reads "Tap again to log" / "39,452 mi" (the odometer it will record) with an outline, for 5 seconds. It reverts if nothing else happens. This is because the dashboard is a wall-mounted touch screen, where a single stray tap shouldn't change anything.
2. **Second tap** (within those 5 seconds) shows "Logging…" and sends `POST /control/api/tire-rotation/<car>`. On success the button disappears. On failure it shows "Couldn't log: …" for a few seconds and stays.
3. The server records the car's **current** odometer (the last real reading, as below) as today's rotation, with the note "logged from the dashboard".

The server re-checks that the car really is due before writing, so a second press from a page that hasn't refreshed yet, or from another device, is refused (409 `not_due`) instead of logging twice. `data.json` is regenerated every 2 minutes, so the page keeps a just-logged car hidden until `data.json` stops listing it (at most 10 minutes).

The interval is **6,250 mi** (Tesla's Model Y guidance; sooner if tread depth differs by 2/32" or more), warning from **500 mi** before. Both are constants in `tire_rotation/rotations.py`.

## Where the numbers come from

- **Odometers:** `sensor.jim_s_tesla_odometer` and `sensor.irina_s_tesla_odometer`, from HA's Tesla Fleet integration (miles, `total_increasing`). Tesla Fleet ships them **disabled**; they were enabled on 2026-12-11, so there's no odometer history before that date.
- **Rotations:** a log file on domus, `/opt/home-intelligence/data/tire_rotations.json`. Nothing the car reports changes when its tires are rotated, so this is the only record.

```json
{
  "rotations": [
    {"car": "irina", "date": "2026-12-11", "odometer_mi": 33170.2},
    {"car": "jim", "date": "2026-12-10", "odometer_mi": 41234.5, "note": "first reading after; sensor was off"}
  ]
}
```

## Logging a rotation from the command line

The button covers the usual case. For anything else (a rotation on an earlier day, an exact number from a shop invoice, correcting a mistake), on domus:

```bash
cd /opt/home-intelligence && python3 -m tire_rotation.log_rotation --car irina
```

- With no `--odometer`, it uses HA's last real odometer reading at or before the rotation (`--date`, default today; `--at HH:MM` for a time that day; end of day for a past date) and prints the reading and when it was recorded. If that's surprising (an old reading from before a drive), pass `--odometer` instead.
- `--odometer 41234.5` records an exact number, e.g. from the car's screen or the shop invoice.
- A second entry for the same car and date is refused unless you pass `--replace`.
- `--note` adds free text.
- A damaged log is never overwritten: fix or move it first.

The file is plain JSON and can also be edited by hand. A mistake shows on the strip ("Tire rotation log unreadable" or "Check tire log") instead of going silent.

## Why it's built this way

- **The last *numeric* odometer state, not the current state.** Every Tesla Fleet reload, including the one the Wi-Fi-arrival automation triggers, sets every Tesla sensor to `unknown` until the car next reports. A sleeping car isn't moving, so its last number is still right. Reading through gaps (`get_last_numeric_reading`) means a reload never shows as "0 miles" or flips the alert off and on. The recorder keeps 365 days on domus, so that last number is always there.
- **No staleness warning on the odometer.** Fleet only updates while a car is awake, and it's awake whenever it's driving, so an old reading means a parked car, not a wrong number.
- **The log lives outside the code.** Each package's `deploy.sh` rsyncs with `--delete`, so a log inside a package directory would be wiped by the next deploy. `/opt/home-intelligence/data/` belongs to no package.
- **"Not logged" counts as overdue.** With no logged rotation there's no baseline, so as far as this knows the car is due. Silence would look the same as "nothing due"; a red button is a one-tap fix.
- **Two taps, not one.** The kiosk is a touch screen on a wall: a sleeve, a pet or a cleaning cloth can tap it. The armed state shows the exact mileage it's about to record.
- **The write goes through the control panel's backend** (`control_panel/server.py`), the dashboards' only backend that changes anything, already proxied by ha-proxy at `/control/api/`. It doesn't use HA's API at all: it reads the recorder database (read-only) for the odometer and writes the log. Like the control panel's other routes, it has no login of its own: anyone on the home network can press it, the same as the thermostat buttons. Since 2027-01-01 `/control/` is refused from the internet, so away from home the dashboard loads but this button fails (`docs/control-panel.md`).
- **Negative miles are a log error.** An odometer can't go backwards, so a reading below the logged one is almost always a typo in the log (e.g. 3,316 for 33,161) and is shown as one.

## Code

```
tire_rotation/
  rotations.py      -- CARS, constants, log load/save, classify(), tire_buttons(),
                       tire_alert_message(), record_rotation(), log_rotation_now()
  log_rotation.py   -- the CLI above
  deploy.sh         -- rsync to domus; creates /opt/home-intelligence/data/
  tests/            -- pytest (run with energy_report/.venv)
```

- `home_dashboard/generate_dashboard.py`: `get_tire_strip()` returns the text alert (log problems only) and the buttons; a damaged log becomes the warning with no buttons, never an exception.
- `home_dashboard/render.py`: ships them as `tire_alert` and `tire_buttons` in `data.json`; the page's `renderStrip()` draws them and handles the two-tap press.
- `control_panel/server.py`: `POST /control/api/tire-rotation/<car>` calls `log_rotation_now()`. Responses: 200 with the rotation; 404 unknown car; 409 `not_due` / `no_odometer` / `duplicate`; 500 `log_error` (damaged log, never overwritten); 503 `recorder_unavailable`.
- `energy_report/ha_recorder.py`: `get_last_numeric_value_at_or_before()` for the CLI's lookup.

Deploying a change: `energy_report`, `tire_rotation`, `home_dashboard` and `control_panel` deploy scripts, then `sudo systemctl restart control-panel` on domus so the backend loads the new code.
