# Gas meter: Itron ERT radio → rtlamr on mrteeny → MQTT → Home Assistant

`gas_collector/` reads the house gas meter's own radio broadcasts with a USB
software-defined radio on mrteeny, and publishes the running total to Home
Assistant over MQTT.

## Why this exists

Enbridge Gas Utah (formerly Dominion Energy Utah / Questar Gas) has no API,
isn't supported by Home Assistant's Opower integration, and reads residential
meters **once a month** by drive-by truck. The customer portal shows 13
months of monthly totals and nothing finer. Researched 2026-12-09; there is no
community integration for the Utah portal either.

The meter's radio module, the thing the truck reads, broadcasts its counter
unencrypted every few seconds to minutes. Reading it locally gives readings
every 15 s to 2 min, with no portal, login or utility involvement.

## Hardware

| Part | Details |
|---|---|
| Gas meter | Schlumberger 400A diaphragm meter, dials in cubic feet, rated 400 ft³/h |
| Radio module | Itron 100G DLS datalogging ERT, **ID 95768604**, ERT type 12 (gas), model 10S, FCC ID EWQ100GDLBS, made 11/07/2017 |
| Receiver | Nooelec NESDR SMArt v5 (RTL2832U + R820T tuner), USB, on mrteeny |
| Antenna | The kit's short coiled UHF whip on the magnetic base, by the glass wall facing the meter (~20 ft away) |

The module broadcasts **SCM+** (EndpointType 156) around 915 MHz. No
neighbours' meters were heard from mrteeny at all.

## Calibration

| Measured 2026-12-10, about 14:44 | Value |
|---|---|
| Dials (1M / 100k / 10k / 1k) | ~2,789,6xx ft³ |
| ERT counter | 178962 |

- **1 count = 10 ft³** (0.1 CCF). 178962 × 10 = 1,789,620, and the
  `789,6` digits line up with the dials.
- **Dial offset = +1,000,000 ft³.** The millions digit is one lower on the
  ERT. The reason is unknown (likely how it was set when installed in 2017);
  the offset is added so the published total matches the dials and
  Enbridge's bills.
- **To confirm (2026-12-11):** photograph the dials again about a day later
  and check that the dial change is 10 × the counter change.

All three numbers live in `gas_collector/config.py` and can be overridden with
`GAS_METER_ID`, `GAS_FT3_PER_COUNT` and `GAS_DIAL_OFFSET_FT3`. **Don't change
them once Home Assistant has data:** HA's long-term statistics for a
`total_increasing` sensor would record the change as a permanent spike or a
meter reset.

## Architecture

```
gas-collector.service on mrteeny (python3 -m gas_collector)
  ├─ child: rtl_tcp -a 127.0.0.1 -p 1234          owns the USB dongle
  └─ child: rtlamr -msgtype=scm+ -filterid=95768604 -format=json -unique=false -symbollength=32
        │ JSON lines
        ▼
  parse.py → validate.py → MQTT (retained, QoS 1) → Mosquitto on domus → HA (MQTT discovery)
```

| Module | Role |
|---|---|
| `config.py` | Meter ID, ft³ per count, dial offset, rated flow; unit conversion |
| `parse.py` | rtlamr JSON line → `Reading`. Drops other meters without logging them |
| `validate.py` | Holds back a decrease or a rise faster than 400 ft³/h until the next reading confirms it |
| `health.py` | Stall watchdog: ok / stale / stuck |
| `radio.py` | Starts, reads and stops rtl_tcp and rtlamr |
| `discovery.py` | HA MQTT-discovery payloads |
| `collector.py` | The loop that wires these together; `--dry-run` publishes nothing |

## What appears in Home Assistant

| Device | Entity | Notes |
|---|---|---|
| Gas Meter | Total | CCF, `device_class: gas`, `state_class: total_increasing`; matches the dials |
| Gas Meter | ERT Count | Diagnostic; the raw counter, no statistics |
| Gas Collector | Problem | On when status isn't `ok` |
| Gas Collector | Status | `ok` / `stale` / `stuck` |
| Gas Collector | Seconds Since Last Reading | |

MQTT topics: `gas_meter/state`, `gas_meter/collector/health`, and
`gas_meter/collector/status` (`online` / `offline`, which is also the last
will).

## Failure handling

- **Child process exits** (dongle unplugged, rtlamr crash): restarted after a
  30 s cooldown.
- **No reading for 10 minutes** with both processes running: both are
  stopped and restarted. The meter transmits every 15 s to 2 min even when
  the counter isn't changing, so 10 minutes means something is wrong.
- **Stopping escalates to SIGKILL** after 3 s. rtl_tcp ignored SIGTERM once
  during testing. The unit uses `KillMode=mixed` and `TimeoutStopSec=15`
  as a backstop.
- **`stuck`**: 3 restarts in a row with no reading. The dongle most likely
  needs unplugging, which software can't do. The Problem entity shows it in
  HA.
- **Implausible readings** are held for one reading (see `validate.py`). A
  real reset (for example the utility swaps the module) lands one reading
  late; a corrupt packet never lands.

## Findings from the bench test (2026-12-10)

- **Debian trixie's stock `rtl-sdr` package works** with the NESDR SMArt v5.
  No vendor driver is needed.
- **The kernel's DVB-T TV driver claims the dongle on plug-in.** It's
  blacklisted in `/etc/modprobe.d/blacklist-rtl-sdr-dvb.conf`.
- **rtlamr's default sample rate is too much for a Pi 3.** It logs "not
  keeping up with rtl_tcp" and silently drops messages: one reading in 3
  minutes. `-symbollength=32` fixed it at about 17% of one core for rtlamr,
  plus about 3% for rtl_tcp.
- **`[R82XX] PLL not locked!` at startup is harmless.** It's printed while
  the tuner settles on its first frequency.

## Deploying

`gas_collector/deploy.sh` syncs the code to `/opt/home-intelligence` and
prints the one-time manual steps: radio packages and rtlamr, the MQTT login
and env file, and the systemd unit.

**MQTT login.** Add a `gas-collector` login to the Mosquitto add-on through
the Supervisor API, as described in `docs/govee-cigar-monitor.md`. The
options endpoint is a full replace: POST the complete options object with
the existing `govee-collector` and `homeassistant` logins still in it.

**Testing without Home Assistant.** Stop the service first, since only one
program can use the dongle. Then run:

```
cd /opt/home-intelligence && python3 -m gas_collector --dry-run
```

It logs each state it would publish, and nothing is sent.

## Known risks

- **Moving mrteeny** (for example to the humidor, as planned) can change
  reception. Re-run the dry run after any move.
- **Low-E coated glass** between the antenna and the meter can block 900 MHz
  signals. It hasn't been a problem at 20 ft.
- **One dongle, one program.** rtl_433 or anything else can't share this
  dongle. A second dongle is the clean way to add other radio sensors.
