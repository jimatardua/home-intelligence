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
an "on-peak charging" alert. The house is on RMP's standard plan, not TOU, and
Jim turned off the cars' off-peak schedule on 2026-12-30, so they charge
whenever they're plugged in.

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
| `charger_negotiating`, `charger_error` | the Wall Connector reports that status. "negotiating" is the post-outage hang that needs a breaker cycle ([hardware.md](../hardware.md)) |
| `below_limit` | a car is connected, the Wall Connector isn't charging, and the plugged-in car's Fleet battery is more than 2 points under its limit and its state isn't "complete" |
| `never_started` | as above but Fleet can't say which car or its level, the session's energy is still under 0.05 kWh, and the car hasn't said "complete" since it was plugged in |
| *(none)* | not connected, charging, or the Wall Connector unavailable/unknown |

The plugged-in car is the one whose Fleet cable sensor is "on" and whose
charging state isn't "disconnected". If both or neither say so, no car is named.

### Known limits

- **Fleet unknown + energy already flowed:** if a charge stops partway and Fleet
  isn't reporting, nothing fires. "Finished" and "stopped early" can't be told
  apart without the car's level.
- **Plugged in already full:** once Fleet has said "complete",
  `binary_sensor.ev_session_full` remembers it until the car is unplugged, so
  a sleeping car doesn't alert (it did on 2026-12-23: Irina's car, full at
  20:04, went "unknown" at 01:30). It's a trigger-based template sensor
  because HA restores those after a restart. If Fleet never says "complete",
  `never_started` can still be a false alarm. The message says so.
- **The Tesla app can read a couple of points lower in the cold.** Fleet has
  both `battery_level` (what we show and compare with the limit) and
  `usable_battery_level`, which drops when the battery is cold. HA has a sensor
  for the second, disabled by default. Likely, not confirmed, as the reason for
  the 2-point gaps seen on 2026-12-23 at 14 °F.
- **No allowance for scheduled charging.** Until 2026-12-30 the alert stayed
  quiet Mon–Fri 18:00–22:00, when the cars' schedule paused charging. If a
  schedule is ever set again, a car waiting for it will alert after 20 minutes.
- **A notification is a hint, not a diagnosis.** Check the plug first, then the
  Tesla app.
- **One phone.** Irina has no Companion app, so she gets nothing directly.

## Files

| File | What |
|---|---|
| `ha_config/custom_templates/ev_charging.jinja` | all the logic, as Jinja macros (HA custom templates) |
| `ha_config/packages/ev_charging.yaml` | the four template binary sensors and two automations that use it |
| `ha_config/tests/test_ev_charging.py` | 53 tests, rendered with HA's own template engine; the Dec 19 stall and Irina's 50% limit are cases |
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
