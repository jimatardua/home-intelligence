# Current Hardware

## Compute

- Proxmox cluster

## Home Lab

- 4 Intel NUCs
- Synology NAS
- Raspberry Pi devices
- Network switches

## Home Assistant Host (domus)

- Raspberry Pi 4, 8GB
- Debian 12 Bookworm (bare metal, not a VM)
- 458GB USB drive
- 192.168.128.20 / domus.ardua.lan
- HA Supervised 4.0.1, machine type raspberrypi4-64. As of 2026-12-13:
  core 2026.12.2, Supervisor 2026.12.2 (auto-updates), Debian 12.15, Docker
  29.10.2, kernel 6.12.119. Add-ons: Mosquitto 7.1.3, Matter Server 9.3.0.
  Core was upgraded from 2026.7.2 on 2026-12-12/13; the steps, checks and
  rollback are in docs/ha-core-upgrade-plan.md
- HACS is built into core since 2026.11 as the **Marketplace**. It refuses
  to install or update anything until its one-time warning has been opened
  and accepted in the UI (accepted 2026-12-13); a refused `update.install`
  returns HTTP 500 and changes nothing
- **Companion app off home Wi-Fi: set its External URL by hand.** HA's own
  `external_url` and `internal_url` are unset. In the app's default "Most
  secure" connection mode it uses the internal URL only on the home Wi-Fi
  network (by name; Tailscale doesn't count), and with no external URL it
  fails with "no URL that we are allowed to use". The browser isn't affected.
  On each phone or tablet: Settings → Companion app → Servers → domus →
  External URL = `https://domus.ardua.com`. Done on Jim's phone 2026-12-13;
  repeat it for any new device or reinstall. Setting HA's Internet URL
  (Settings → System → Network) may let the app pick it up instead; untried
- Installed with `BYPASS_OS_CHECK=true` — installer wants Debian 13; Debian 12
  works in practice but this is unsupported. Revisit before any Supervisor
  major-version update; do not assume auto-updates are safe unattended.
- Currently located in the basement — no UPS. Planned relocation to the
  family room, see "Planned" below.
- **Needs both Ethernet (primary) and Wi-Fi connected, not just Ethernet.**
  Found the hard way (2026-07-28): disabling Wi-Fi to fix a DNS issue (see
  below) broke connectivity to Matter-over-Thread devices (e.g. the Eve
  Weather sensor) entirely -- domus only picks up a route to the Thread
  mesh's IPv6 prefix via Wi-Fi's Router Advertisements, apparently because
  the Echo acting as Thread border router doesn't propagate that route the
  same way over the wired segment, even though both are on the same IPv4
  subnet. Confirmed directly: with Wi-Fi off, `ip -6 route` had no route to
  the mesh prefix and `ping6` failed with "Network is unreachable"; with
  Wi-Fi back on, the route appeared (`proto ra`, via `wlan0`) and
  connectivity was restored.
- **DNS must resolve consistently across both interfaces.** The real
  incident here wasn't Wi-Fi's fault: pfSense's DHCP server was handing out
  an extra, occasionally-unreliable DNS server (`192.168.128.3`) alongside
  the primary one, which `systemd-resolved` aggregated across both
  interfaces into an inconsistent resolver list -- causing chronic,
  intermittent lookup failures for Tesla Fleet, weather-upload automations,
  and anything else calling an external host. Disabling Wi-Fi entirely was
  briefly used as a workaround and made a good test case, but was the wrong
  fix (see above) -- the actual fix was correcting the DHCP server's
  configuration to hand out one consistent, reliable DNS server, which
  makes running both interfaces safe again.
- **Tesla vehicles don't answer ICMP ping, even fully awake and online.**
  Found live (2026-07-29) debugging why the Tesla WiFi-arrival automation
  never fired: a `ping` binary_sensor against each car's DHCP-reserved IP
  stayed `off` through a real arrival, even though the car's
  `device_tracker` (Tesla Fleet cloud data) correctly showed it home.
  Confirmed via `gateway.ardua.lan` (pfSense) directly -- `arp -a` showed a
  fresh ARP entry for the car's MAC and `pfctl -s state` showed live
  established TCP/UDP connections to Tesla's own cloud IPs, yet `ping` to
  that same IP got 100% loss from both the gateway itself and domus. Not a
  sleep/timing race, not a DHCP mismatch -- the car simply never answers
  ICMP echo, full stop. Fixed by reading presence from pfSense's own ARP
  table instead of pinging: a dedicated pfSense user (`ha-arp-monitor`)
  with an SSH key restricted via `authorized_keys`'
  `command="/usr/sbin/arp -an"` (forced command -- overrides anything the
  client requests, no shell, no argument injection surface, verified
  directly against the live account). Two real pfSense gotchas hit setting
  this up: (1) pfSense locks a user's Unix account (`pw lock`, blocking SSH
  entirely regardless of password) unless it holds one of a specific set of
  privileges -- `User - System: Shell account access` is required just to
  avoid the lock, even though the forced command means the granted shell is
  never actually reachable; (2) pfSense regenerates `~/.ssh/authorized_keys`
  from its own `config.xml` on every User Manager save, silently deleting
  any key placed on the filesystem by hand -- the (restricted) key must be
  entered into the GUI's "Authorized SSH Keys" field to survive future
  saves. `binary_sensor.carport_jim_s_tesla_wifi` /
  `..._irina_s_tesla_wifi` (the old `ping` sensors) are superseded by
  `..._arp` sensors of the same shape; the old `ping` integration entries
  can be removed from Settings > Devices & Services once confirmed stable.
- **A Docker daemon restart on domus (not a full host reboot) can leave HA
  Supervised down for a long time with no self-healing.** Found live
  (2026-08-14): an infrastructure-side patch run restarted Docker on domus
  without rebooting the host (deliberately, per that project's own notes,
  due to domus's known-fragile boot history). Every Supervisor-managed
  container has `RestartPolicy: no` by design — confirmed across all of
  them (`homeassistant`, `hassio_supervisor`, `hassio_cli`, `hassio_audio`,
  `hassio_dns`, `hassio_multicast`, `app_core_mosquitto`) — because
  Supervisor manages container lifecycle itself via its own watchdog
  rather than delegating to Docker, so it retains full control during
  updates/backups/safe-mode transitions. Most containers reattached to the
  restarted daemon within seconds on their own, but `homeassistant` and
  `app_core_mosquitto` (the MQTT broker add-on) did not — both sat fully
  stopped (clean exit code 0, not crashed) for ~47 minutes until noticed
  and restarted by hand. Supervisor's watchdog appears built to catch the
  app *inside* a running container crashing, not a container being
  stopped by something outside its own orchestration (like an external
  `systemctl restart docker`).
  **The correct fix is Supervisor's own commands, not raw Docker**: `ha
  core restart` for core; add-ons need `ha apps restart <slug>` (e.g.
  `core_mosquitto`), not `docker start` — demonstrated live: `docker start
  app_core_mosquitto` left the container running but with broken internal
  DNS registration (HA logged `Failed to connect to MQTT server due to
  exception: [Errno -5] Name has no usable address`), only resolved by
  restarting it through Supervisor's own orchestration instead.
  Downstream effects while this was undiagnosed: `home_dashboard`/
  `cigar_dashboard`'s cron jobs crash-looped on
  `sqlite3.OperationalError: attempt to write a readonly database` (HA's
  clean shutdown tore down the recorder DB's WAL sidecar files, which our
  unprivileged read-only connections can't recreate until HA's own writer
  reopens them), freezing both dashboards on stale data — including the
  home dashboard showing a "button up the house" banner that was accurate
  when generated but 47 minutes stale by the time it was actually seen.
  Not thought to be a frequent failure mode (this was the first
  occurrence) — no watchdog built for it; if it recurs, worth adding a
  periodic check that Supervisor-managed containers are actually running
  and re-issuing the Supervisor-native restart command when they aren't.
  Backlogged in `~/Developer/infrastructure`'s `TASKS.md` ("Someday")
  rather than here, since it's an infrastructure/watchdog concern, not
  application code in this repo.

## Gas Meter

- Schlumberger 400A diaphragm gas meter (cubic feet, rated 400 ft³/h)
  with an Itron 100G DLS datalogging ERT radio module, ID `95768604`,
  ERT type 12. Utility: Enbridge Gas Utah, which reads it monthly by
  drive-by truck and has no API.
- Nooelec NESDR SMArt v5 USB software-defined radio on mrteeny, with the
  kit's short UHF whip on the magnetic base by the glass wall facing the
  meter (~20 ft). Receives the module's unencrypted SCM+ broadcasts
  (~915 MHz) every 15 s to 2 min. Runs `gas_collector` -- see
  `docs/gas-meter.md`.
- One ERT count is 1 ft³, and the counter is the register Enbridge bills
  from. The mechanical dials read 100,000 ft³ higher (calibrated against the
  bill, 2026-12-11).

## Cigar Storage Monitoring

- 3x Govee H5075 Bluetooth LE thermo-hygrometer -- `TH01` in the Whynter
  wineador (primary storage), `TH02` in an old wooden humidor repurposed as
  a "drybox," `TH03` loose on the desk (ambient reference). Fixed MACs
  (not randomized), decoded via community-reverse-engineered manufacturer
  data -- see `docs/govee-cigar-monitor.md`.
- Raspberry Pi 3, `mrteeny.ardua.lan` -- lives permanently in the office,
  in BLE range of all 3 sensors (domus is not). Runs `govee_collector` as
  a systemd service (`User=jramsey`, no elevated Bluetooth privileges
  needed -- confirmed live, not assumed), publishing to an MQTT broker
  (Mosquitto, installed as an HA add-on on domus) rather than the
  SSH-forced-command pattern used for the pfSense ARP bridge -- mrteeny is
  a general-purpose box under full control, unlike pfSense, so MQTT is the
  better-fit standard pattern here. Eventually planned to be Velcro-mounted
  to the back of the humidor.
- **Adding any MQTT `logins` entry to the Mosquitto add-on disables
  anonymous access broker-wide** -- broke HA's own "Add MQTT integration"
  flow (which defaults to blank username/password) until a second,
  dedicated `homeassistant` login was added alongside the collector's own
  `govee-collector` login. Full writeup in `docs/govee-cigar-monitor.md`.
- **Do not run another independent BLE-scanning script on mrteeny while
  `govee-collector` is live.** Found live (2026-08-08): a second script
  reading the same 3 sensors, left running overnight, coincided with the
  collector going ~8 hours silently stale and later failing to restart
  with `org.bluez.Error.InProgress` -- BlueZ has no clean multi-client
  discovery story on one adapter. Needed a real adapter reset to recover
  (`hciconfig hci0 down`/`up` + `systemctl restart bluetooth`). The
  collector now has a self-healing watchdog for silent stalls, but not for
  a fully stuck adapter -- see `docs/govee-cigar-monitor.md`'s "Known
  risks" for the manual recovery command if this happens again.

## Outdoor Lighting

- 4x Onforu Wi-Fi spotlights, rear of house, all on one ordinary wall
  switch (normally switched off -- they have no power most of the time).
  On the `ComancheIOT` SSID, which the GFiber router serves (10.0.128.0/24),
  not pfSense -- deliberately kept off the internal `Comanche` network.
  IPs are DHCP reservations in the GFiber app (set 2026-12-02); the GFiber
  app lists all four under the default hostname `lwip0` and can't rename
  them, so this table is the name-to-device mapping.

  | Name (Onforu app) | MAC               | IP           |
  |-------------------|-------------------|--------------|
  | Rear Spot 1       | d8:c8:0c:d1:9b:0e | 10.0.128.194 |
  | Rear Spot 2       | d8:c8:0c:d1:9c:f6 | 10.0.128.150 |
  | Rear Spot 3       | d8:c8:0c:d1:98:dd | 10.0.128.145 |
  | Rear Spot 4       | d8:c8:0c:d1:97:c6 | 10.0.128.242 |

- Very likely Tuya-based: all four expose TCP 6668 (Tuya local protocol),
  and they were the only hosts on 10.0.128.0/24 doing so -- confirmed
  2026-12-02 by power-cycling the wall switch and rescanning (all four
  disappeared, nothing else did). Reachable from the internal network via
  pfSense. Planned: local control from Home Assistant via tuya-local, no
  Onforu app.
- **Rear Spot 2 moved to Home Assistant (2026-12-02).** Re-paired from the
  Onforu app into Tuya's own app ("Tuya – Smart Life, Smart Living") and
  added to HA with tuya-local, using the cloud-assisted QR login (no Tuya
  developer project needed). tuya-local isn't in HACS's default list; it was
  added as a custom repository (`make-all/tuya-local`). It ran 2026.8.0 until
  the core upgrade, and has been on 2026.11.2 since 2026-12-13 (config
  entries migrated 13.22 → 13.26, one-way; all four spots re-tested). Updates
  can be taken normally now. Detected as `cct_lightbulb`: `light.rear_spot_2`,
  white only, 2700-6500 K. Also exposes `time.rear_spot_2_timer` and
  `switch.rear_spot_2_do_not_disturb`. Keep do-not-disturb off so the
  light comes on when the wall switch restores power. On/off, brightness and
  warmth were verified live via the HA API.
- **Spots 1, 3 and 4 followed the same day**, so all four are now in the
  Tuya app and Home Assistant, and the Onforu app is no longer used. Each is
  a `cct_lightbulb` on protocol 3.5 at its reserved IP, as
  `light.rear_spot_1`/`_3`/`_4` (plus the matching `time.*_timer` and
  `switch.*_do_not_disturb`, all left off). On/off, brightness (10-100%) and
  2700/4000/6500 K were verified live on each via the HA API, then each was
  restored to its previous state. HA's integration entries for these three
  are titled "Rear spot N" (lowercase "s"); the entity IDs aren't affected.
- HA's discovery also offered two non-spotlight devices on the internal
  network. One was an Espressif-chip device at 192.168.128.245
  (`b4:e6:2d:1e:2e:6f`) listening on the Tuya port; it hasn't been
  identified.
- **When the wall switch is off, HA keeps showing the last state for about
  3.5 minutes.** Measured 2026-12-02: tuya-local logged "Device Unreachable"
  at 10:16:12 but `light.rear_spot_2` stayed `on` until 10:19:34, when it
  went `unavailable`. After power returned it reconnected and showed `on`
  within the 10 s watch interval. A 30-second power cut never showed as
  unavailable at all. Automations that check the light's state should allow
  for that lag. The lights answer ping from domus, which is a fallback
  if a reachability sensor is ever needed.
- Rear Spot 4 briefly had `Comanche` set as a fallback SSID as a test;
  removed 2026-12-02. Don't re-add it -- the lights belong on the IoT
  network only.

## HVAC

- Nest Thermostat
- Nest temperature sensor

## Vehicles

- Tesla Model Y (Red, 2026)
- Tesla Model Y (Gray, 2023)

## Electrical

Main house panel

Pool house panel

Tesla Wall Connector connected through pool house panel.

- Gen 3, on the `ComancheIOT` SSID at `10.0.128.108` (DHCP reservation in the
  GFiber app, set 2026-12-11), firmware 26.42.0. Local read-only API, no
  auth: `/api/1/version`, `/vitals`, `/lifetime`, `/wifi_status`. In HA as the
  core Tesla Wall Connector integration since 2026-12-11. Both cars charge
  only from it. Its `total_power` sensor overstates on this split-phase
  circuit; the energy counters are right. See `docs/cars-dashboard.md`.
- **It can hang in "negotiating" after a power outage; a breaker cycle fixes
  it.** Found live 2026-12-15: after a ~2.5 h outage it came back powered
  (238 V), on Wi-Fi and with no alerts, but would not charge. `/vitals`
  showed `evse_state` 6 (HA status `negotiating`), `contactor_closed` false,
  a flat pilot (`pilot_high_v` = `pilot_low_v` = 8.7, so no current on
  offer) and `evse_not_ready_reasons` [4, 14]; the car reported `no_power`.
  Re-plugging the car did not clear it. Fix: unplug the car, turn the Wall
  Connector's breaker in the pool house panel off for about a minute, back
  on, plug in again -- it went to state 11 (`charging`) within ten seconds
  and ramped to 40.8 A. For comparison, healthy idle is state 1 with reasons
  [2, 4, 8], healthy charging is state 11 with reasons [1]. Tesla does not
  document the reason codes, so the root cause is unconfirmed (a hung state
  from a messy power restore is the guess). Check with
  `curl http://10.0.128.108/api/1/vitals` before blaming the car.

## Planned

- Emporia Vue
- Relocate domus from the basement to the family room (next to the
  existing Pi, `ralph`) -- motivated by needing real Thread border router
  connectivity for a future outdoor weather sensor (see roadmap.md Phase 3);
  a basement border router would need its signal to cross both a floor and
  an exterior wall to reach an outdoor device. Needs a small UPS at the new
  location, since domus currently has none. Move via clean shutdown
  (`ha host shutdown` / `sudo shutdown -h now`), not a live power pull.
