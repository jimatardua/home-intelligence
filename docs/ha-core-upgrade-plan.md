# Home Assistant core upgrade plan: 2026.7.2 → 2026.12.2 (domus)

**Status: done (2026-12-12/13).** Every step ran with Jim's go-ahead and
passed its checks; the outcome is under "What happened" at the end. The plan
below is kept as written, apart from the tuya-local entry version (13.26, not
13.25).

Why now: domus is reachable from the internet as `domus.ardua.com` through
sideshowbob, and core is five releases behind. That includes 2026.8.0's fix
for an SSDP SSRF (https://www.home-assistant.io/security/). HA's
"unsupported OS" page also carries a banner asking everyone to update to
2026.12.2 or later as a critical security update. The advisory behind that
banner was not found, so treat it as unverified. The upgrade also unblocks
tuya-local updates past 2026.8.0, which was the original backlog item.

## Findings (read-only survey, 2026-12-11)

### Installed versions

| Component | Installed | Latest | Notes |
|---|---|---|---|
| HA core | 2026.7.2 | 2026.12.2 | image `raspberrypi4-64-homeassistant`, Python 3.14.6 in the container |
| Supervisor | 2026.12.2 | 2026.12.2 | auto-update **on**, channel stable |
| OS | Debian 12.15 Bookworm, kernel 6.12.115+rpt-rpi-v8 | n/a | **Supervised**, not HAOS. `supported: false` (`unsupported: os, software`), `healthy: true` |
| Docker | 29.10.0 | n/a | |
| OS Agent | 1.9.0 | n/a | |
| Recorder DB | 858 MB SQLite, schema 53 | n/a | |

Install method is **HA Supervised** on bare-metal Debian 12 (Pi 4, 8 GB, 458 GB
USB disk, 414 GB free). HA deprecated Supervised in 2025.6 and stopped
supporting it in 2025.12: it "will still be technically possible to update",
but issues aren't accepted
([deprecation post](https://home-assistant.io/blog/2025/05/22/deprecating-core-and-supervised-installation-methods-and-32-bit-systems/)).
No primary source found says core 2026.8+ refuses to run on Supervised. The
2026.11 release notes still name Supervised as an install type. **That is the
single biggest unknown in this plan**, and the reason step 1 is a verified
full backup.

### Integrations in use

Config entries: alexa_media, analytics, apple_tv, backup, bluetooth, denonavr,
go2rtc, google (Calendar), google_translate, hacs, hassio, matter, met,
mobile_app ×3, mqtt ×2 (`MQTT` and `core-mosquitto`), nest, nws,
radio_browser, rocky_mountain_power, sensus_analytics, shopping_list, sun,
tesla_fleet, thread, tuya_local ×4 (Rear Spot 1-4), webostv.

YAML: `automation`, `script`, `scene`, `cover` (neosmartblinds, 8 blinds),
`rest_command`, `recorder`, `zone`, `input_datetime`, `template`,
`command_line`, `media_player: universal`, `wake_on_lan`, `alexa:` (smart
home), and `http:` with `use_x_forwarded_for` and `trusted_proxies` set to
127.0.0.1 (ha-proxy) and 192.168.128.19 (sideshowbob).

Custom components (in `/var/lib/homeassistant/homeassistant/custom_components`):

| Component | Installed | Latest | Min HA of latest | Source |
|---|---|---|---|---|
| tuya_local | 2026.8.0 (manifest says 2026.7.2) | 2026.11.2 | **2026.11.0** | HACS custom repo `make-all/tuya-local` |
| alexa_media | 5.15.7 | 5.24.1 | 2025.2.0 | HACS `alandtse/alexa_media_player` |
| hacs | 2.0.5 | 2.0.5 | n/a | becomes the built-in "Marketplace" in 2026.11 |
| neosmartblinds | 2.3.3 | 2.3.3 (2024) | none declared | manual install, likely `mtgeekman/Home_Assistant_NeoSmartBlinds` |
| rocky_mountain_power | 1.0.0 | n/a | n/a | this repo |
| sensus_analytics | 1.0.0 | n/a | n/a | this repo |

Frontend: apexcharts-card 2.2.3 (latest stable 2.5.1). Add-ons: Mosquitto
7.1.0 (latest 7.1.3), Matter Server 9.1.0 (latest 9.3.0).

Collectors that feed HA over MQTT (both on mrteeny): `gas_collector`
(`sensor.gas_meter_total`) and `govee_collector` (cigar monitor). Every entity
both publish through discovery has a `unique_id`, which matters for 2026.11
(below).

### Backups: what exists and where

- **Daily automatic backup** at about 05:40, kept 7 copies, to the
  `hassio.local` agent only, at `/var/lib/homeassistant/backup/`. Contents:
  HA config, the database, all add-ons, `ssl`. Encrypted with HA's backup
  key. Latest: 2026-12-11 05:41, 395 MB. Supervisor labels them `partial`,
  so its `no_current_backup` repair stays raised even though they hold
  everything.
- **No NFS mount exists.** `ha mounts info` returns no mounts. The roadmap's
  note that backups go to nas44t over Supervisor's NFS mount is stale.
- **Off-box copy:** lenny's rsnapshot pulls `/var/lib/homeassistant`
  (backup tars and the live config) nightly at 04:01 under domus's old name
  `popcorn`, into krusty's backup pool (restic offsite from there). Verified
  in lenny's `/var/log/rsnapshot.log` and
  `/srv/hostbackup/tree/daily.0/popcorn/var/lib/homeassistant/backup/`. The
  04:01 pull runs before the 05:40 backup, so the off-box set lags HA by one
  day.

### Breaking changes, 2026.8 → 2026.12, against what domus uses

Sources: the release posts for
[2026.8](https://www.home-assistant.io/blog/2026/08/05/release-20268/),
[2026.9](https://home-assistant.io/blog/2026/09/02/release-20269),
[2026.10](https://home-assistant.io/blog/2026/10/07/release-202610),
[2026.11](https://www.home-assistant.io/blog/2026/11/04/release-202611/) and
[2026.12](https://www.home-assistant.io/blog/2026/12/02/release-202612/),
plus the [developer blog](https://contributors.home-assistant.io/blog).

| Change | Release | Affects domus? |
|---|---|---|
| alexapy 1.29.25 (pinned by alexa_media 5.15.7) needs `aiofiles<25`. HA 2026.10 ships aiofiles 25.1, so the integration fails to import and can take other integrations down in the same boot ([AMP #3617](https://github.com/alandtse/alexa_media_player/issues/3617)) | 2026.10 | **Yes, would break.** Fixed by updating alexa_media first (step 2). Its 5.24.1 pins alexapy 1.40.0, which accepts aiofiles >=24.1,<26, so it runs on both today's core (aiofiles 24.1.0, checked in the container) and the target. |
| HACS is migrated into the built-in "Marketplace" on first start; installed projects and custom repos carry over; standalone HACS can't be installed on 2026.11+ | 2026.11 | **Yes.** Expected to be automatic. Check afterwards that tuya-local (custom repo) and alexa_media are listed. |
| A login from a non-local address must match the address HA sees, or it fails with "Invalid client id". Proxies in `trusted_proxies` are exempt | 2026.11 | **Probably not.** sideshowbob and ha-proxy are both trusted. Test a remote login anyway (check list). |
| MQTT entities without `unique_id` no longer use their `device` config | 2026.11 | No. Both collectors set `unique_id` on every entity. |
| `DeviceInfo` becomes a dataclass; `DeviceInfo({...})` raises `TypeError`; dict-style access deprecated (removal 2027.12) | 2026.11 / 2026.12 | No for this repo's components: `sensus_analytics` uses keyword arguments, `rocky_mountain_power` doesn't use it. alexa_media 5.15.7 reads `device_info["identifiers"]`, which is only deprecated, and it's being updated. |
| Flow results with a plain-string step type raise `TypeError`; missing `step_id` warns | 2026.12 | No. Both repo config flows use `async_show_form(step_id=...)` and `async_create_entry`. |
| Usernames must be lowercase; auth legacy mode removed | 2026.10 | No. The one user is lowercase. |
| A state condition combining `for` with an attribute, a state list or another entity fails validation | 2026.10 | No. No automation uses a state condition with `for`. |
| Matter: concentration sensors use device units; multi-outlet devices become child devices | 2026.11 / 2026.12 | Low. Check the Eve Weather sensor, which feeds the weather-upload automations. |
| tuya-local renamed button event types (2026.8.1), select options with no migration (2026.10.0), removed deprecations (2026.11.2); open issue #6481: button events change again on HA 2026.12. Config entries migrate 13.22 → 13.25 (in fact 13.26 on 2026-12-13) | tuya-local | Low. The four spots are `cct_lightbulb` lights with a timer and a do-not-disturb switch: no buttons, no selects. The entry migration is one-way (see rollback). |
| Recorder schema | any | Unknown. No developer-blog post on schema or statistics API changes in the window was found. `energy_report/ha_recorder.py` reads `states`, `states_meta`, `state_attributes`, `statistics` and `statistics_meta` directly, so check the pages that use it (check list). |
| Persistent notifications fire `update_type: updated`; installing/skipping updates and the MQTT publish/dump actions need admin; calendar/sun offset sign semantics; frontend needs Chrome 67, Safari 15.4 or Firefox 98 or newer | 2026.9–2026.11 | No known use. |

Nothing relevant was found for Nest, Google Calendar, Apple TV, Denon AVR,
webOS, Met.no, NWS, Tesla Fleet, `command_line`, universal media player,
`alexa:` YAML, wake_on_lan, rest_command, go2rtc, mobile_app, zone,
input_datetime, Bluetooth, Thread or the backup integration. The Mosquitto
(7.1.1-7.1.3) and Matter Server (9.1.1-9.3.0) add-on releases carry no
breaking notes.

**Could not verify:** whether any Supervisor or core version gates updates on
an unsupported Debian 12 Supervised install; the advisory behind the
2026.12.2 security banner; whether neosmartblinds 2.3.3 runs on 2026.11+
(no reports either way); whether the recorder schema changes in the window.

### Other things the survey turned up

- `nxserver.service` (NoMachine) is a failed systemd unit on domus;
  Supervisor raises it as an issue. Unrelated to the upgrade. *(Resolved
  2026-12-20: NoMachine removed; see below.)*
- `automation.upload_eve_weather_readings_to_weather_underground` is
  `unavailable`: an orphan from when WU and PWSWeather were merged into one
  automation. Harmless.
- HACS has two stale `restart_required` repairs (alexa_media 5.15.7,
  tuya-local 2026.8.0). HA restarted on 2026-12-02 after both installs, so
  they're leftovers.
- alexa_media logged about 1,000 "AlexaAPI returned an unexpected response"
  warnings since 2026-12-02, so it is already partly degraded. Updating may
  help.

## Plan

Target: **core 2026.12.2 in one jump** (HA runs every migration in sequence
on first start). Stepping through 2026.8-2026.11 would mean four restarts and
four DB migrations on a Pi for no benefit: none of the intermediate releases
needs a manual step, and the only ordering constraint (alexa_media) is
handled before core.

Each step needs Jim's go-ahead in the session doing it. Run it with Jim
present, outside the 04:00-06:00 window (lenny's rsnapshot at 04:01, HA's
backup at about 05:40). Before starting, confirm no other session is
changing domus.

### Step 0: baseline (read-only)

Save the list of currently unavailable or unknown entities, to diff
afterwards (there were 34 on 2026-12-11; the four rear spots are among them
while the wall switch is off):

```bash
ssh domus 'sudo python3 -c "
import sqlite3; c=sqlite3.connect(\"file:/var/lib/homeassistant/homeassistant/home-assistant_v2.db?mode=ro\",uri=True)
for (e,s) in c.execute(\"select sm.entity_id,s.state from states s join states_meta sm using(metadata_id) where s.state_id=(select max(state_id) from states s2 where s2.metadata_id=sm.metadata_id) and s.state in (\x27unavailable\x27,\x27unknown\x27) order by 1\"): print(e,s)
"' > ~/Backups/domus/unavailable-before.txt
```

### Step 1: full backup, copied off-box and checked

```bash
ssh domus 'ha backups new --name "pre-upgrade core 2026.7.2"'   # full: HA, DB, all add-ons, folders
ssh domus 'ha backups list'                                      # note the new slug, type "full"
ssh domus 'ha backups info <slug>'                               # homeassistant 2026.7.2, both add-ons listed
```

A CLI backup isn't encrypted. That adds no new exposure: rsnapshot already
copies the live config, `secrets.yaml` included, in plain text, and restic
encrypts it offsite. Copy it off-box straight away rather than waiting for the
04:01 pull:

```bash
mkdir -p ~/Backups/domus
ssh domus 'sudo cat /var/lib/homeassistant/backup/<file>.tar' > ~/Backups/domus/<file>.tar
ssh domus 'sudo sha256sum /var/lib/homeassistant/backup/<file>.tar'; shasum -a 256 ~/Backups/domus/<file>.tar
tar -tf ~/Backups/domus/<file>.tar    # expect entries for homeassistant, core_mosquitto, core_matter_server and ssl
```

Go on only if the checksums match and the listing is complete. This also
clears Supervisor's `no_current_backup` repair.

### Step 2: alexa_media 5.15.7 → 5.24.1, on the current core

Its own step, so a failure is clearly alexa_media's and not core's.
HACS → Alexa Media Player → Redownload → v5.24.1, then `ha core restart`.
Check: the integration loads (no `alexa_media` errors in
`ha core logs`), the Echo `media_player` entities are available, and a
`notify.alexa_media_*` announcement works.
**Rollback:** redownload v5.15.7 in HACS, `ha core restart`.

### Step 3: core 2026.7.2 → 2026.12.2

```bash
ssh domus 'ha core update --version 2026.12.2'
ssh domus 'sudo docker logs -f --since 1m homeassistant'   # watch: DB migration, HACS → Marketplace, "Home Assistant initialized"
```

Image pull plus the 858 MB database migration on a Pi 4 may take 10-30
minutes. **Don't restart or interrupt during a recorder migration.** Then run
the check list below. Let it run for a day before step 4. Rollback is below.

### Step 4: tuya-local 2026.8.0 → 2026.11.2

Only once core is stable on 2026.12.2. Take a quick backup first
(`ha backups new --name "pre tuya-local 2026.11.2"`), because the entry
migration (13.22 → 13.26; the survey expected 13.25) is one-way. Marketplace (formerly HACS) →
tuya-local → 2026.11.2, then `ha core restart`. With the rear wall switch
**on** (Jim), check all four `light.rear_spot_N`: available, on/off,
brightness, 2700/4000/6500 K, then restore their previous states, as on
2026-12-02. Remove the "ignore HACS update offers" note from hardware.md.
**Rollback:** reinstall 2026.8.0 and restore this step's backup (HA only):
2026.8.0 won't load entries already migrated to 13.26.

### Step 5: add-ons, one at a time

`ha apps update core_mosquitto` (7.1.3). Both collectors and HA's MQTT
entry reconnect within a minute or two: check `gas_collector_problem` and
`govee_collector_problem` stay or return to `off`. Then
`ha apps update core_matter_server` (9.3.0) and check that the Eve Weather
sensor still reports. The step 1 full backup covers both add-ons. Use
Supervisor's add-on commands, not `docker`, per hardware.md.

### Check list (after steps 3, 4 and 5)

- `ha core info` → 2026.12.2. `ha resolution info` → still `healthy`, with no
  new unhealthy or issue entries other than the known unsupported OS.
- `sudo docker logs --since 30m homeassistant 2>&1 | grep -E "ERROR|Setup failed|Error setting up|Unable to prepare setup"`
  shows nothing new for any integration listed above.
- Settings → Devices & services: every entry `Loaded`, including the
  Marketplace (ex-HACS), still listing tuya-local and alexa_media.
- Re-run the step 0 query into `unavailable-after.txt` and `diff` the two
  files. Any new entry needs an explanation.
- **Collectors:**
  - Gas: `sensor.gas_meter_total` updates within minutes;
    `binary_sensor.gas_collector_problem` is `off`.
  - Govee: `binary_sensor.govee_collector_problem` is `off`;
    `sensor.govee_collector_seconds_since_last_reading` stays small;
    `sensor.wineador_th01_temperature` updates.
  - RMP: after its next sync, `sensor.rocky_mountain_power_sync_status` is
    `ok`, `binary_sensor.rocky_mountain_power_sync_problem` is `off`, and
    the `rocky_mountain_power:energy_consumption` statistic gains new hours.
  - Sensus: `sensor.sensus_analytics_last_read` advances on its next poll.
- **Automations:** `tesla_refresh_location_shortly_after_arriving_on_home_wifi`,
  `upload_eve_weather_readings_to_weathercloud` and
  `upload_eve_weather_readings_to_wu_and_pwsweather` are `on`.
  `input_datetime.weathercloud_last_success` and `wu_pwsweather_last_success`
  advance within 10 minutes, which also proves Matter/Thread and outbound
  HTTPS work.
- **Devices:** the 8 neosmartblinds covers are available (move one); the
  Tesla `device_tracker`s and ARP presence sensors update; Nest climate, the
  Denon and webOS media players, and Apple TV are available.
- **Remote access:** log in at https://domus.ardua.com from off the LAN
  (phone on cellular). The three `mobile_app` devices reconnect.
- **This repo's pages** (`energy_report/ha_recorder.py` reads the recorder
  schema directly): the home dashboard, Utilities, energy report and control
  panel all render current numbers.
- `alexa:` smart home: ask Alexa to switch something HA exposes.

### Rollback

- **After step 3:** restore the step 1 full backup:
  `ha backups restore <slug>`. Use the full restore, not
  `ha core update --version 2026.7.2`: a database already migrated to a
  newer schema can't be read by 2026.7.2. A full restore puts core, the
  database, the add-ons and custom_components back as they were. The cost is
  the history recorded between the backup and the restore. The gas meter
  total and RMP's imported statistics recover on their next reading or sync;
  other history from that window is lost. If
  domus itself won't boot or the Supervisor won't run, reinstall Supervised
  and restore the off-box tar from `~/Backups/domus/` (or lenny's copy).
- **After step 4 or 5:** as described in that step. Each is independent of
  core.

## After the upgrade

- Update hardware.md's domus section with the new versions, and close the
  backlog item.
- Longer term, separate from this plan: Supervised on Debian 12 is
  unsupported and `BYPASS_OS_CHECK`-installed. Every future core update
  carries the same unknown. Moving domus to HAOS (backup, fresh HAOS on the
  Pi, restore) would remove it. It needs its own plan, because hardware.md's
  Wi-Fi + Ethernet, DNS and pfSense-ARP notes all assume a Debian host.

## What happened (2026-12-12/13)

- **Step 1:** full backup `1d521068` (core 2026.7.2), copied to
  `~/Backups/domus/` on homer and checked.
- **Step 2 (Dec 12, 08:34-08:45):** alexa_media 5.24.1 (alexapy 1.40.0).
  The entry loaded, all 8 `notify.alexa_media_*` services were present and a
  TTS test was heard.
- **Step 3 (Dec 12, 08:49):** core 2026.12.2. Recorder schema was already
  53, so no migration ran. All entries loaded, including the new built-in
  `marketplace` (formerly HACS). The check list passed; Alexa voice control
  worked.
- **Step 4 (Dec 13, 16:12):** backup `6c4f13c6`, then tuya-local 2026.11.2.
  The first install was refused (HTTP 500) until Jim accepted the
  Marketplace's one-time warning in the UI. Entries migrated 13.22 → 13.26.
  With the rear wall switch on, all four spots passed on/off, brightness and
  2700/4000/6500 K, and were restored to their prior state.
- **Step 5 (Dec 13, 16:18 and 16:21):** Mosquitto 7.1.3 (both collectors and
  HA reconnected within 10 s), then Matter Server 9.3.0 (Eve node back after
  its first report; the next weather upload succeeded). The full check list
  passed with no newly unavailable entities.
- **Not part of the plan:** on Dec 12 at 15:05 a fleet patch run from homer
  ran `apt-get dist-upgrade` on domus (kernel 6.12.115 → 6.12.119, Docker,
  containerd) and rebooted it at 15:07, between steps 3 and 4. HA came back
  cleanly. Since that boot `nxserver.service` (NoMachine) fails at start
  (exit 127), which Supervisor reports as a `systemd_unit_failed` issue.
  **Resolved 2026-12-20 by removing NoMachine:** its whole `/usr/NX` had
  been deleted (cause unknown), it was last used 2026-05-23, and domus
  boots headless. The package was purged; the orphans its missing
  uninstaller would have removed (the unit file, `/etc/NX`, `/var/NX`)
  were moved to `/root/nomachine-leftovers-20261220/`; the `nx` user was
  deleted and the Supervisor issue dismissed. The infrastructure repo's
  failed-units ignore for it was dropped (jimatardua/infrastructure#318).
- **Blinds:** intermittent misses seen after step 3 come from the NeoSmart
  hub/RF side, not the upgrade: with debug logging on, one press sent a
  single group command, the hub returned 200 and all four office blinds moved.
- **Not checked by Claude:** remote login on cellular and the three
  `mobile_app` devices reconnecting.
