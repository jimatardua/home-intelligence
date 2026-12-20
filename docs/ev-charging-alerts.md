# EV charging alerts

Two Home Assistant alerts for the Teslas, both sent to Jim's iPhone (the only
phone with the HA Companion app). Built 2026-12-20 after two real misses:

- **2026-12-19 (Sat):** Jim's Tesla was plugged in at 13:27 at 69% of an 80%
  limit. Fleet said charging "stopped" (not "complete"), and the Wall
  Connector sat at "ready" with 0.0 kWh for the session until 14:56. No charger
  reboot, and Tesla sent no notification. About 1.5 hours of charging lost.
- **2026-12-15 to 12-18:** Irina's charge limit went from 80% to 50% at 17:37 on
  Dec 15 (the evening of the power outage; who or what changed it is unknown)
  and wasn't noticed until it was set back at 15:59 on Dec 18.

Deliberately **not** built: a "you forgot to plug in" reminder (not needed) and
an "on-peak charging" alert. Both cars already have the off-peak schedule set,
even though the house is on RMP's standard plan, not TOU.

## The alerts

| Alert | Fires when | Notification |
|---|---|---|
| Car not charging | `binary_sensor.ev_charging_stalled` has been on for **20 minutes**; at most once every 3 hours | names the car, its level and limit, or the charger fault |
| Charge limit set low | a car's `binary_sensor.<car>_charge_limit_low` has been on for **30 minutes** | names the car and its limit |

The Cars page also shows a warning line on a car's card while its limit is below
70% (`cars_dashboard/render.py` `LOW_CHARGE_LIMIT_PCT`; it uses the last *real*
reading, so it stays up through Fleet dropouts).

The home dashboard (`/dashboard/`) shows both alerts in its bottom strip,
left of the battery readings, after the same 20- and 30-minute holds as the
notifications: "Jim's Tesla plugged in but not charging" (or "Wall Connector
stuck negotiating: cycle its breaker") in red, "Irina's Tesla charge limit 50%
(usually 80%)" in amber. It reads the three sensors from the recorder
(`home_dashboard/ev_alerts.py`; the car comes from the stalled sensor's `car`
attribute) and decides nothing itself. See docs/home-dashboard.md, "EV
charging alerts in the strip".

### What counts as "not charging"

Both cars charge only from the one Wall Connector. Its local API (polled every
30 s) is trusted for whether a car is plugged in and drawing power. Tesla Fleet
(cloud, often stale or "unknown" while a car sleeps) is used only for which car
it is, its battery level and its limit. `ev_stall_reason()` in
`ha_config/custom_templates/ev_charging.jinja` returns:

| Reason | When |
|---|---|
| `charger_negotiating`, `charger_error` | the Wall Connector reports that status (any time, even in the scheduled pause). "negotiating" is the post-outage hang that needs a breaker cycle ([hardware.md](../hardware.md)) |
| `below_limit` | a car is connected, the Wall Connector isn't charging, and the plugged-in car's Fleet battery is more than 2 points under its limit and its state isn't "complete" |
| `never_started` | as above but Fleet can't say which car or its level, and the session's energy is still under 0.05 kWh |
| *(none)* | not connected, charging, the Wall Connector unavailable/unknown, or **Mon–Fri 18:00–22:00** (the cars' scheduled pause) |

The plugged-in car is the one whose Fleet cable sensor is "on" and whose
charging state isn't "disconnected". If both or neither say so, no car is named.

### Known limits

- **Fleet unknown + energy already flowed:** if a charge stops partway and Fleet
  isn't reporting, nothing fires. "Finished" and "stopped early" can't be told
  apart without the car's level.
- **Plugged in already full, with Fleet unknown:** `never_started` fires, a
  false alarm. The message says so.
- **The pause window is fixed** at Mon–Fri 18:00–22:00. If the cars' schedule
  changes, change `EV_PAUSE_START_HOUR` / `EV_PAUSE_END_HOUR`. Holidays are
  treated as weekdays.
- **A notification is a hint, not a diagnosis.** Check the plug first, then the
  Tesla app.
- **One phone.** Irina has no Companion app, so she gets nothing directly.

## Files

| File | What |
|---|---|
| `ha_config/custom_templates/ev_charging.jinja` | all the logic, as Jinja macros (HA custom templates) |
| `ha_config/packages/ev_charging.yaml` | the three template binary sensors and two automations that use it |
| `ha_config/tests/test_ev_charging.py` | 41 tests, rendered with HA's own template engine; the Dec 19 stall and Irina's 50% limit are cases |
| `ha_config/deploy.sh` | syncs both folders to domus and runs `ha core check` |
| `home_dashboard/ev_alerts.py` | the dashboard strip's reader and wording (tests: `home_dashboard/tests/test_ev_alerts.py`) |

HA loads `packages/` because `configuration.yaml` on domus has
`homeassistant: packages: !include_dir_named packages` (added 2026-12-20).
Package automations show up in Settings → Automations but **can't be edited in
the UI**; change the YAML here and redeploy.

## Deploy

```bash
ha_config/deploy.sh
```

```bash
ssh domus "ha core check && ha core restart"
```

Custom templates load only at startup, so a change to the `.jinja` file needs
the restart.

## Tests

Same throwaway venv as the Sensus tests (HA 2026.x needs Python ≥ 3.14.2):

```bash
/tmp/ha-venv/bin/python -m pytest ha_config/tests -q
```
