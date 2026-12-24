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

Settled 2026-12-11 against the Enbridge bill for 11/14–12/9/2026:

| | 2026-12-10 ~14:45 | 2026-12-11 ~08:14 | Change |
|---|---|---|---|
| Dials (100k / 10k / 1k / 100 ft³ digits) | 278,96x ft³ | 279,3xx ft³ | ~380 ft³ |
| ERT counter | 178962 | 179344 | 382 |

- **1 count = 1 ft³.** 382 ft³ in about 17.5 hours is about 5.2 CCF a day;
  the bill shows 137 CCF over 26 days, 5.3 CCF a day (0.48 Dth/day).
- **No offset: the published total is Enbridge's billing register.** The
  bill's meter reading on 12/9 was 1782 CCF, which is the ERT count / 100
  (the count reached 178962 the next afternoon after about 7 CCF more).
  So Enbridge bills from the ERT, and HA's total matches the bill. The
  mechanical dials read exactly 100,000 ft³ (1,000 CCF) higher than the
  ERT; that is deliberately not applied.
- **How the first attempt went wrong.** The dial labelled "1,000,000 PER
  REV" was first read as the millions digit, but each digit on it is a tenth
  of a revolution, 100,000 ft³. That made every dial reading 10× too high and
  gave "10 ft³ per count with a 1,000,000 ft³ offset". A second dial photo
  could not catch it, because the same misreading scaled both days equally.
  Only the bill's usage rate, an independent number, exposed it. The
  collector ran for about two minutes with the wrong numbers on 2026-12-11.
  The retained MQTT messages were cleared before HA compiled any statistics.

Both numbers live in `gas_collector/config.py` and can be overridden with
`GAS_METER_ID` and `GAS_FT3_PER_COUNT`. **Don't change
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
| `config.py` | Meter ID, ft³ per count, rated flow; unit conversion |
| `parse.py` | rtlamr JSON line → `Reading`. Drops other meters without logging them |
| `validate.py` | Holds back a decrease or a rise faster than 400 ft³/h until the next reading confirms it |
| `health.py` | Stall watchdog: ok / stale / stuck |
| `radio.py` | Starts, reads and stops rtl_tcp and rtlamr |
| `discovery.py` | HA MQTT-discovery payloads |
| `collector.py` | The loop that wires these together; `--dry-run` publishes nothing |

## What appears in Home Assistant

| Device | Entity | Notes |
|---|---|---|
| Gas Meter | Total | CCF, `device_class: gas`, `state_class: total_increasing`; matches the meter reading on Enbridge's bills |
| Gas Meter | ERT Count | Diagnostic; the raw counter, no statistics |
| Gas Collector | Problem | On when status isn't `ok` |
| Gas Collector | Status | `ok` / `stale` / `stuck` |
| Gas Collector | Seconds Since Last Reading | |

MQTT topics: `gas_meter/state`, `gas_meter/collector/health`, and
`gas_meter/collector/status` (`online` / `offline`, which is also the last
will).

`sensor.gas_meter_total` is also the gas source of HA's Energy Dashboard,
priced at $1.04/CCF (see [utilities-dashboard.md](utilities-dashboard.md),
"HA's own Energy Dashboard").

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
- **Objects next to the antenna** can stop reception completely. On
  2026-12-23 the antenna was bumped and ended up behind a small speaker, and
  no packets arrived for about 21 minutes. Moving it a few inches, to the
  front of the speaker, brought them back. The likely cause is the speaker
  blocking or detuning the whip, though this wasn't tested. Keep speakers,
  metal and other electronics out of the path to the glass, ideally a foot or
  more away. Restarting the collector doesn't help, and it resets the
  10-minute silence timer, so the status reads `ok` for a while even with no
  signal.
- **One dongle, one program.** rtl_433 or anything else can't share this
  dongle. A second dongle is the clean way to add other radio sensors.
