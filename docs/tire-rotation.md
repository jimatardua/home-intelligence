# Tire rotation alert

When either Tesla is near or past its next tire rotation, the home dashboard's bottom strip says so, beside the battery message. There's no page for it: two cars and one number each don't need one. Added 2026-12-11 (v1.0.62).

## What it shows

| Car's state | Strip text | Color |
|---|---|---|
| more than 500 mi to go | nothing | |
| within 500 mi | "Rotate tires: Irina's Tesla in 420 mi" | caution (amber) |
| past due | "Rotate tires: Jim's Tesla 1,250 mi overdue" | warn (red) |
| no rotation logged | "Log tire rotation: Jim's Tesla" (one clause for all such cars) | caution |
| odometer below the logged reading | "Check tire log: Jim's Tesla odometer below it" | warn |
| log file damaged | "Tire rotation log unreadable" | warn |
| car hasn't reported an odometer yet | nothing | |

Messages are grouped so each verb appears once, worst first, e.g. "Rotate tires: Irina's Tesla 120 mi overdue · Jim's Tesla in 300 mi"; the color is the worst of them. The wording is kept short because the strip shares its row with four battery readouts, leaving roughly 75 characters on the kitchen iPad (1024 px); longer text wraps to a second line.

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

## Logging a rotation

On domus:

```bash
cd /opt/home-intelligence && python3 -m tire_rotation.log_rotation --car irina
```

- With no `--odometer`, it uses HA's last real odometer reading at or before the rotation (`--date`, default today; `--at HH:MM` for a time that day; end of day for a past date) and prints the reading and when it was recorded. If that's surprising (an old reading from before a drive), pass `--odometer` instead.
- `--odometer 41234.5` records an exact number, e.g. from the car's screen or the shop invoice.
- A second entry for the same car and date is refused unless you pass `--replace`.
- `--note` adds free text.
- A damaged log is never overwritten: fix or move it first.

The file is plain JSON and can also be edited by hand. A mistake shows on the strip ("Tire rotation log unreadable" or "check the log") instead of going silent.

## Why it's built this way

- **The last *numeric* odometer state, not the current state.** Every Tesla Fleet reload, including the one the Wi-Fi-arrival automation triggers, sets every Tesla sensor to `unknown` until the car next reports. A sleeping car isn't moving, so its last number is still right. Reading through gaps (`get_last_numeric_reading`) means a reload never shows as "0 miles" or flips the alert off and on. The recorder keeps 365 days on domus, so that last number is always there.
- **No staleness warning on the odometer.** Fleet only updates while a car is awake, and it's awake whenever it's driving, so an old reading means a parked car, not a wrong number.
- **The log lives outside the code.** Each package's `deploy.sh` rsyncs with `--delete`, so a log inside a package directory would be wiped by the next deploy. `/opt/home-intelligence/data/` belongs to no package.
- **"Not logged" nags on purpose.** Silence would look the same as "nothing due", and the fix is a single command.
- **Negative miles are a log error.** An odometer can't go backwards, so a reading below the logged one is almost always a typo in the log (e.g. 3,316 for 33,161) and is shown as one.

## Code

```
tire_rotation/
  rotations.py      -- CARS, interval constants, log load/save, classify(), tire_alert_message()
  log_rotation.py   -- the CLI above
  deploy.sh         -- rsync to domus; creates /opt/home-intelligence/data/
  tests/            -- pytest (run with energy_report/.venv)
```

`home_dashboard/generate_dashboard.py` calls `get_tire_alert()`, which turns a damaged log into the warning message instead of an exception. `render.py` ships it as `tire_alert` in `data.json` and draws it in the strip. `energy_report/ha_recorder.py` gained `get_last_numeric_value_at_or_before()` for the CLI's lookup.
