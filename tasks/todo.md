# Plan: gas meter collector (rtlamr on mrteeny → MQTT → Home Assistant)

Status: **live on mrteeny since 2026-12-11.** Calibration was corrected to 1 ft³/count with no offset (see the 2026-12-11 review below).

## What's already proven (2026-12-10)

- **The meter:** an Itron 100G DLS ERT on the gas meter, ID `95768604`. It sends **unencrypted SCM+** messages (EndpointType 156) that the Nooelec NESDR SMArt v5 dongle on mrteeny receives, roughly every 15 s to 2 min. No other meters were heard.
- **The software on mrteeny:**
  - Debian's stock `rtl-sdr` package works.
  - The kernel DVB driver is blacklisted in `/etc/modprobe.d/blacklist-rtl-sdr-dvb.conf`.
  - rtlamr v0.9.7 is at `~/go/bin/rtlamr`.
  - It must run with `-symbollength=32`. The default rate makes the Pi 3 drop samples. At 32 it uses about 17% of one core, plus about 3% for rtl_tcp.
- **Units: 1 count = 10 ft³.** At 14:44 the dials read about 2,789,6xx ft³ and the radio count was 178962. 178962 × 10 = 1,789,620, so the lower digits match and the millions digit is off by one. The offset is probably +1,000,000 ft³.
- **rtl_tcp ignores SIGTERM** and needed SIGKILL.
- **Home Assistant on domus is 2026.7.2, and the built-in Energy Dashboard has never been set up** (there is no `.storage/energy`). Electricity and water are shown through the project's own dashboards.

## Design

A new package, `gas_collector/`, built and deployed the same way as `govee_collector/`. The same engineering approach applies: pure logic kept separate from I/O, unit tests that need no radio hardware, a watchdog, and health entities in Home Assistant.

```
Gas meter ERT ──915 MHz──▶ NESDR dongle ─USB─▶ mrteeny
   gas-collector.service (python3 -m gas_collector)
     ├─ child: rtl_tcp -a 127.0.0.1
     └─ child: rtlamr -msgtype=scm+ -filterid=95768604 -format=json -symbollength=32
          │ one JSON line per reading
          ▼
     parse → validate → convert → MQTT (retained, QoS 1) ──▶ Mosquitto on domus ──▶ HA (MQTT discovery)
```

### Modules

- **`parse.py`** (pure). Turns one rtlamr JSON line into a `Reading(consumption_count, received_at)`, or `None`.
  - Drops anything that isn't SCM+ or whose ID isn't ours. rtlamr's `-filterid` already filters, so this is a second check.
  - **Never logs other meters' IDs or readings.** This is a privacy rule.
- **`validate.py`** (pure). A plausibility filter, following `govee_collector`'s confirm-before-accept approach for battery jumps.
  - **Maximum plausible increase.** The meter is rated at 400 ft³/h (Schlumberger 400A), so the most a reading can rise is `400 ft³/h × elapsed time + 1 count`.
  - **Implausible readings:** a decrease, or a jump above that maximum, is held back. It's accepted only if the next reading agrees with it. A real counter reset or a swapped module is then accepted after one more reading, and a single bad reading never is.
- **`convert.py`** (pure).
  - `ft³ = count × 10 + DIAL_OFFSET_FT3`, then `CCF = ft³ / 100`.
  - The multiplier, offset and meter ID live in one config block (environment variables, with defaults in code).
- **`discovery.py`** (pure). The Home Assistant MQTT-discovery messages.
  - **Gas meter total:** `device_class: gas`, `state_class: total_increasing`, unit **CCF**, 2 decimals. Its number should match the dials and Enbridge's bills.
  - **Raw ERT count:** a diagnostic entity, for debugging.
  - **Collector health:** a Problem binary sensor, a Status sensor, and a Seconds-Since-Last-Reading sensor. These follow the same pattern as `govee_collector`.
  - All entities use an availability topic and an MQTT last will (LWT), so they go "offline" if the collector disconnects.
- **`collector.py`** (I/O).
  - **Startup:** starts rtl_tcp and waits for its port. Then starts rtlamr and reads its stdout line by line.
  - **Publishing:** sends a new state whenever an accepted reading changes. It also re-sends every 5 min as a heartbeat.
  - **Stall watchdog:** if no reading arrives in 10 min, it stops both child processes (SIGTERM, then SIGKILL after 3 s) and restarts them.
  - **Health states:**
    - **ok:** readings arriving normally.
    - **stale:** the watchdog is restarting the radio.
    - **stuck:** 3 restarts in a row produced no reading. This most likely means the USB dongle has wedged and needs a human, which a Home Assistant alert can catch.
- **`systemd/gas-collector.service`**
  - `KillMode=control-group` and `TimeoutStopSec=10`, so a hung rtl_tcp gets SIGKILLed instead of blocking restarts.
  - `Restart=always`.
  - The MQTT password comes from `/etc/gas-collector.env` (root, mode 600, not in the repo).
- **`deploy.sh`.** Follows `govee_collector/deploy.sh`:
  - rsyncs the code to `/opt/home-intelligence`.
  - Prints the manual steps rather than running them: install rtlamr to `/usr/local/bin` (pinned to v0.9.7), write the env file, then install and enable the unit.

### Home Assistant and the broker

- **Broker login.** Add a `gas-collector` login to the Mosquitto add-on through the Supervisor API, with its own password. Two known pitfalls:
  - The options endpoint is a **full replace**, so the whole options object must be POSTed or the existing logins are lost.
  - This must not break the existing `govee-collector` and `homeassistant` logins.
- **What HA gets.** The entities come from MQTT discovery; no HA config edits are needed. Long-term statistics start automatically because of `state_class: total_increasing`.

## Order of work

1. [x] Write the pure modules and their tests: parse, validate, convert, discovery and the watchdog transitions.
2. [x] Write `collector.py`, the systemd unit and `deploy.sh`. Test the child-process handling with fake executables.
3. [x] **Gate: tomorrow's dial check, 2026-12-11 at about 14:45.** The dial change must equal 10 × the radio-count change. Confirm `DIAL_OFFSET_FT3` then. Nothing publishes to Home Assistant before this. The reason is that HA statistics for a `total_increasing` sensor record a permanent jump if the multiplier or offset changes after data starts.
4. [x] Create the broker login, deploy to mrteeny, then enable and start the service.
5. [x] Check live:
   - the entities appear in HA;
   - the total matches the dials;
   - the health entities read "ok";
   - killing rtl_tcp triggers a watchdog restart;
   - `govee-collector` is unaffected (CPU, MQTT).
6. [x] Docs (VERSION and CHANGELOG are still to do, at merge time):
   - `docs/gas-meter.md`;
   - `hardware.md` (the dongle and the meter);
   - `architecture.md` and `roadmap.md`;
   - `VERSION` 1.0.59 and a `CHANGELOG` entry;
   - lessons, if any come up.
7. [x] Branch, PR, merge, and tag `v1.0.59`.

## Out of scope: backlog candidates

- Gas cost in dollars from Enbridge Gas Utah's tariff.
- A gas tile or chart in `home_dashboard`.
- Setting up HA's built-in Energy Dashboard, which has never been configured.
- A derived flow-rate sensor (ft³/h), for example "furnace running now".
- A second dongle for rtl_433 sensors.

## Failure modes and the safeguard for each

| Risk | Safeguard |
|---|---|
| rtl_tcp hangs, or the dongle wedges | Watchdog kill and restart. SIGKILL fallback in the unit. "stuck" health shows in HA. |
| A corrupt reading, or the counter resets | rtlamr's CRC check, plus validate.py's hold-and-confirm. |
| Wrong multiplier or offset ruins HA statistics | Step 3 gate: nothing publishes until the dial check passes. |
| The utility swaps the meter or ERT, so the ID changes | Stops receiving. Goes stale, then stuck, which shows as a Problem in HA. The ID is a config value. |
| Neighbours' data leaks | Filtered at rtlamr and again in parse.py. Other IDs are never logged or published. |
| Load on the Pi 3 affects govee_collector | About 20% of one core, measured. Checked again during live verification. |
| mrteeny moves (the humidor plan) | Reception is checked again after any move (noted in docs). |

## Review (2026-12-10)

- **Built:** `gas_collector/`, 88 tests, all passing. The existing 107 `govee_collector` tests still pass.
- **Changes from the plan:**
  - Unit conversion lives on `MeterConfig` in `config.py`, not in a separate `convert.py`.
  - Added `--dry-run`, which runs the radio and validation but publishes nothing. Useful for the calibration check and after moving mrteeny.
- **Dry run on mrteeny, 4 min, real meter:**
  - First reading after about 28 s.
  - Logged `total_ccf 27896.2` (= 2,789,620 ft³, matching the dials).
  - Clean SIGTERM shutdown, with no rtl_tcp or rtlamr left running.
- **Deployed so far:** `deploy.sh` synced the code to `/opt/home-intelligence/gas_collector`, and `rtlamr` is installed at `/usr/local/bin`. The systemd unit is not installed, there is no MQTT login yet, and nothing has been published.
- **DRY debt (deliberate):** the MQTT setup and the watchdog duplicate `govee_collector`'s. They're backlogged to merge once this has run live, to avoid changing the live govee service in this same change.

## Review (2026-12-11): going live

- **The dial gate passed but was wrong.** Both dial photos had been misread 10× ("1,000,000 PER REV" is the 100,000s digit), so they agreed with each other on 10 ft³/count and a 1,000,000 ft³ offset. The 12/09/2026 Enbridge bill (137 CCF over 26 days, about 5.3 CCF/day, meter index 1782 = ERT count / 100) showed the real calibration: **1 ft³/count, no offset**. The total now matches the bill; the dials read 100,000 ft³ higher. See `tasks/lessons.md`.
- **What reached HA with the wrong numbers:** the service ran about 2 minutes and published 27,934.4 CCF. It was stopped, every retained `gas_meter/*` and discovery topic was cleared (HA removed the entities), and `statistics_meta` was checked empty: no long-term statistics were recorded. A few history rows with the bad value remain until the recorder's normal 10-day purge.
- **Broker login:** `gas-collector` added through the Supervisor API (full options object; `govee-collector` and `homeassistant` kept; backup at `~/mosquitto-options-backup-2026-12-11.json` on domus). Mosquitto only picks up new logins on restart, so the add-on was restarted with `ha apps restart core_mosquitto`; govee-collector reconnected within seconds.
- **Live checks:** HA shows `sensor.gas_meter_total` 1793.44 CCF, the ERT count, status "ok" and problem "off". Killing rtl_tcp made the watchdog restart the pipeline in under a second. govee-collector kept publishing. Load on mrteeny: rtlamr ~20% of one core, rtl_tcp ~4%, the collector ~1%.
- **Gas rate** derived from the bill (about $1.04/CCF all-in) is recorded in the backlog cost item.

