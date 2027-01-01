# Changelog

All notable changes to this project are documented here. Version is tracked
in the root `VERSION` file (this project has no single package manifest, so
`VERSION` is the canonical source of truth; the RMP HA integration's own
`manifest.json` version is independent, scoped to Home Assistant's own
per-integration update tracking).

## [1.0.81] - 2027-01-01
- Control panel: each blind now gets its own command 2.5 seconds apart, instead of one for the whole room, and the move is sent twice more, 22 seconds after the round before, because some office blinds miss the radio signal (new `control_panel/blinds.py`). Office 1 and 3 also had outdated codes in Home Assistant since their motors were replaced; docs/control-panel.md says what to change after a motor swap.

## [1.0.79] - 2026-12-30
- EV charging alerts: "plugged in but not charging" now works on weekday evenings too. It used to stay quiet Mon-Fri 6-10 pm, when the cars' off-peak schedule paused charging; that schedule is off now that the house is staying on RMP's standard plan. The energy report no longer says the cars are scheduled off-peak.

## [1.0.78] - 2026-12-29
- Utilities page: the month's electricity use and cost now include an estimate for the hours RMP never reports, labelled on the card (new `energy_report/missing_hours.py`). For the 10/20-11/19/2026 bill: 1,051-1,058 kWh against 1,054 metered, up from 920-940. For 11/20-12/22/2026 it prices at $164.02 against the $163.34 in RMP's "energy insights" email.

## [1.0.77] - 2026-12-24
- gas-meter.md: moving the gas antenna a few inches can stop reception completely (almost 15 hours lost on 2026-12-23/24); after any move, wait for several new readings rather than trusting the `ok` status.

## [1.0.76] - 2026-12-23
- Utilities page: the electricity cost now includes RMP's surcharges and taxes, read from the 10/20-11/19/2026 bill and reproducing it to the cent (new `energy_report/bill_charges.py`). It was about 20% under a real bill before.
- Confirmed that RMP never fills in the hours it leaves unreported (docs/rmp-integration.md).

## [1.0.75] - 2026-12-23
- EV alerts: no more false "plugged in but not charging" for a car that was already full when plugged in. New `binary_sensor.ev_session_full` remembers, across HA restarts too, that the car said "complete" until it's unplugged, so Fleet going "unknown" overnight no longer alerts.

## [1.0.74] - 2026-12-20
- Home dashboard: the EV charging alerts (car not charging, charge limit set low) now show in the bottom strip, after the same 20/30-minute holds as the phone notifications. New `home_dashboard/ev_alerts.py` and `energy_report.ha_recorder.get_current_state_since`; the HA stalled sensor gained a `car` attribute.

## [1.0.73] - 2026-12-20
- EV charging alerts: an HA notification when a plugged-in car isn't charging (20 min; Wall Connector stuck, car under its limit, or no energy at all) and when a car's charge limit is set below 70% (30 min), plus a matching warning on the Cars page. New `ha_config/` (HA package + custom Jinja templates, tests on HA's own template engine, deploy script); domus now loads `packages/`.

## [1.0.72] - 2026-12-20
- Sensus water: the meter odometer is converted from ft³ (SLC's `latestReadUsage` unit, whatever `usageUnit` says) so it reads real CCF; old wrong-unit recorder history cleared on domus. HA's Energy Dashboard set up with RMP electricity, gas ($1.04/CCF), water and the Wall Connector. NoMachine removed from domus (its failed unit is gone). The GFiber spotlight-blocking item is dropped as not achievable.

## [1.0.71] - 2026-12-15
- hardware.md: the Tesla Wall Connector can hang in "negotiating" after a power outage (seen 2026-12-15); how to recognise it from `/vitals` and the breaker-cycle fix.

## [1.0.70] - 2026-12-14
- Energy report: RMP's Schedule 1 rate change of 2026-08-10 (Third Revision of Sheet 1.2) added as a second tariff version; August's standard-plan cost is split at the change with the 400 kWh block prorated by days, and the Cars page's charging cost spreads each month over its days so August is split too.

## [1.0.69] - 2026-12-13
- hardware.md: how to make the HA Companion app connect off home Wi-Fi (set its External URL to https://domus.ardua.com).

## [1.0.68] - 2026-12-13
- Record the finished HA core upgrade on domus (2026.7.2 → 2026.12.2, then tuya-local 2026.11.2, Mosquitto 7.1.3, Matter Server 9.3.0): new versions and the Marketplace warning in hardware.md, the outcome in the plan, roadmap and backlog item closed, NoMachine failure logged.

## [1.0.67] - 2026-12-12
- Energy report: a month-by-month table comparing the standard plan, TOU as used, and TOU with all car charging moved off-peak, with the on-peak charging in its own column and a note on what it cost; the sensitivity note now says its levers are savings within TOU, not against the standard plan.

## [1.0.66] - 2026-12-12
- Cars page: stop showing the frunk and trunk open after a Tesla Fleet reload while a car sleeps (the integration reports "open" when it has no value); an "open" now counts only if the car's lock had a real state in the same reload burst.
- Energy report and home dashboard: EV kWh now come from the Cars page's hourly charging (Wall Connector meter, else each car's charge_energy_added counter) instead of integrating Fleet's charger_power, which held a car's charging power while it slept and overcounted (~240 kWh for Irina, Dec 1-3).

## [1.0.65] - 2026-12-11
- Add `docs/ha-core-upgrade-plan.md`: a read-only survey of domus (versions, integrations, custom components, backups), the release notes for 2026.8 through 2026.12 checked against them, and a staged upgrade plan to core 2026.12.2 with a check list and rollback steps. Nothing on domus was changed. Corrects the roadmap's backup note: there is no NFS mount, and the off-box copy comes from lenny's rsnapshot.

## [1.0.64] - 2026-12-11
- Cars page: compare each month's charging with what the same miles would have cost in a gas car (a 2025 BMW 530i xDrive on premium for Jim's Tesla, a 2023 RAV4 AWD on regular for Irina's; Salt Lake City pump prices, hand-maintained in `cars_dashboard/gas.py`). Cost per mile now uses only the charging in the span the miles cover, so a month where odometer history starts partway through no longer sets a whole month's cost against part of a month's miles. The monthly table's Efficiency column is renamed Charging efficiency.

## [1.0.63] - 2026-12-11
- Add the Cars page (`/cars/`, `cars_dashboard/`, also in the kiosk's swipe order): both Teslas' battery, charging, location, locks and tire rotation; home charging per car per month with its cost on RMP's standard plan (what the charging added to the bill) and cost per mile; the Wall Connector's live session and lifetime energy (newly added to HA); and trends for estimated range at 100%, drain while parked, and efficiency vs. outside temperature. Charging energy comes from each car's battery counter and the Wall Connector meter, not Fleet's charger power, which overcounts after a car sleeps (backlog item for the energy report). See `docs/cars-dashboard.md`.

## [1.0.62] - 2026-12-11
- Add tire rotation buttons to the home dashboard's bottom strip: one per Tesla within 500 mi of, or past, its next rotation (every 6,250 mi), yellow before due and red after. Two taps record the car's current odometer through a new control panel endpoint (`POST /control/api/tire-rotation/<car>`). Odometers come from the Tesla Fleet sensors (newly enabled); rotations are kept in a log on domus. New `tire_rotation/` package with a `log_rotation` CLI. See `docs/tire-rotation.md`.

## [1.0.61] - 2026-12-11
- Add a Gas Today tile to the home dashboard: today's use in CCF, its cost with taxes, and whether gas is flowing now, from the same reader as the Utilities page (`utilities_dashboard.summary.gas_now`). Warns when the gas meter stops reporting.

## [1.0.60] - 2026-12-11
- Add the Utilities page (`/utilities/`, `utilities_dashboard/`): electricity, water & sewer, and gas with current use, month-to-date cost estimates (RMP Schedule 1, SLC bill incl. fixed sewer, Enbridge rate GS) and 30-day daily bars, read from HA's long-term statistics. Adds a statistics reader to `energy_report/ha_recorder.py` and moves the pages' duplicated atomic-write and float helpers into `site_shared`. See `docs/utilities-dashboard.md`.

## [1.0.59] - 2026-12-11
- Add `gas_collector`: reads the gas meter's Itron ERT radio (SCM+, ID 95768604) with rtlamr and an RTL-SDR dongle on mrteeny, and publishes the total in CCF (matching Enbridge's billing register, 1 ft³ per count) to Home Assistant over MQTT, with a radio watchdog and health entities. See `docs/gas-meter.md`.

## [1.0.58] - 2026-12-03
- Add a Backlog section to `roadmap.md`: move the camera smart plug and patio switch to ComancheIOT, plus three optional Tuya/Alexa/HA follow-ups.

## [1.0.57] - 2026-12-02
- Document Rear Spots 1, 3 and 4 moving to Home Assistant via tuya-local (all four spotlights now off the Onforu app), with live test results, in `hardware.md`.

## [1.0.56] - 2026-12-02
- Document Rear Spot 2's move to Home Assistant via tuya-local (pinned version, entities, ~3.5 min unavailable lag) in `hardware.md`; add `tasks/lessons.md`.

## [1.0.55] - 2026-12-02
- Record the four rear Onforu (Tuya-based) spotlights in `hardware.md`: names, MACs, GFiber-reserved IPs on ComancheIOT, and how they were identified.

## [1.0.54] - 2026-11-25
- Add a shared favicon (lime house) to every domus dashboard via `site_shared/favicon.py`. Deploy `site_shared` first.

## [1.0.53] - 2026-11-18

- Low-battery indicator for the battery-powered sensors, prompted by the
  Drybox Govee's batteries dying unannounced on 2026-11-17. The home
  dashboard's lone bottom-right `🔋 100%` (outdoor Eve sensor only) is
  now a labeled strip -- Outdoor, Wineador, Drybox, Desk -- that turns a
  sensor amber at or below 20% ("Replace Drybox batteries") and red when
  it has stopped reporting for more than 15 minutes ("Drybox sensor not
  reporting"), since a dead battery reports nothing rather than a low
  number. The cigar dashboard's cards colour their battery line by the
  same rules. Threshold and grace period are both measured from the
  recorder, not guessed (20% gave about 19 hours' notice on the Drybox's
  real discharge curve; 10% would have given 5.5). New shared
  `site_shared/battery.py`, `energy_report.ha_recorder
  .get_last_numeric_reading()`, and an amber `--caution` theme token.
- `govee_collector` now drops the corrupt packets all three sensors
  occasionally emit (16 on record: battery 0/62/191-215 for one publish
  interval, often with garbage temperature/humidity): `decode.py` rejects
  a battery byte above 100, and `apply_advertisement()` holds back any
  battery jump of more than 10 points until the next packet confirms it.
- 49 new test cases; all suites green. The kiosk iPad needs one manual reload
  to pick up the new strip. See `docs/home-dashboard.md` ("Battery
  strip") and `docs/govee-cigar-monitor.md` ("Corrupt packets and battery
  status").

## [1.0.52] - 2026-10-10

- Sensus Analytics (SLC water) integration deployed to domus and verified
  against the live portal. Fix the "Last Read" sensor, which read the
  API's future-dated day-bucket marker `lastRead` instead of
  `latestReadTime`; add tests using the real captured values. Add
  `translations/en.json` and relabel the tier fields as being in the
  selected Unit Type (CCF for SLC) instead of "Gallons", with field
  descriptions. Record the live findings, recommended SLC configuration
  and test-environment recipe in `docs/sensus-analytics-water.md`,
  replacing the "blocked on credentials" section.

## [1.0.51] - 2026-09-16

- Add a Cumulative/Latest-month toggle to the RMP TOU report's top KPI
  cards (`energy_report/`), alongside the existing
  Observed/Monthly-projection/Annual-projection toggle. "Latest month"
  shows the real, unscaled cost for the most recent calendar month
  actually present in the archive -- not a projection, and deliberately
  not tied to wall-clock `date.today()` (RMP sync has gone stale for
  days before; using the data's own latest month avoids ever showing a
  KPI card for a month with zero data). New `_current_month_snapshot()`
  helper in `generate_report.py` reuses the monthly `MonthlyCost` rows
  `billing.py` already computes for the cumulative KPIs -- just the
  latest month's row, unscaled. Also fixed a latent bug this surfaced:
  the page's `setTab()` toggle function operated on `.tab`/`.tabpanel`
  globally, so a second independent toggle group on the same page would
  have deactivated the first group's selection on any click; generalized
  to a scoped `setTab(scope, name, btn)`. 10 new tests; full suite (115)
  green. See `docs/tou-report.md`'s "Design decisions" section.

## [1.0.50] - 2026-09-09

- Add `custom_components/sensus_analytics/`, a fork of
  [zestysoft/sensus_analytics_integration](https://github.com/zestysoft/sensus_analytics_integration)
  (Apache-2.0) vendored and patched to pull water usage from Salt Lake City
  Public Utilities' Sensus Analytics customer portal
  (`my-slc.sensus-analytics.com`), matching
  `custom_components/rocky_mountain_power`'s placement and testing shape.
  Patches: the setup and options forms' password field was a plaintext
  `str` (the options form even pre-filled the real password back in as its
  visible default) -- now a masked `selector.TextSelector`, and the
  options flow re-validates credentials instead of writing them
  unvalidated; the same login call was implemented twice against the same
  endpoint (`aiohttp` in `config_flow.py`, `requests` in
  `coordinator.py`) -- consolidated into a new `api.py`, now the only file
  in the package making an HTTP request; a dead `is_matching()` override
  removed; `update_interval` moved to a named constant and changed from a
  hardcoded 5 minutes to a documented 30; and the modernization to
  `entry.runtime_data` incidentally fixed a real bug where changing
  credentials via the options flow never actually took effect (the old
  client instance, with old credentials baked in, kept being reused).
  Added 40 tests (`test_api.py`, `test_sensor.py`, `test_config_flow.py`)
  where none existed upstream. Full write-up in
  `docs/sensus-analytics-water.md`. Deployment to `domus` and live
  verification remain blocked on getting portal credentials from Irina,
  who is the one who actually uses this site.

## [1.0.49] - 2026-09-09

- Fix the BLE watchdog reporting `ok` while the collector was completely
  blind. A kernel-level HCI lockup on mrteeny left hci0 accepting every
  BlueZ call while delivering zero advertisements; because `run()` reset
  `last_advertisement_at` on any `scanner.start()` that didn't raise, and
  only counted a failure when it did raise, health published `ok` for 13
  hours -- `stuck` was unreachable, so `ble_auto_reset.py` never escalated
  and the outage surfaced only as blank readings on `/cigars/` that a
  human noticed. An advertisement is now the only evidence a restart
  worked: `after_restart_attempt()` never advances the staleness clock and
  counts every attempt as a failure until the BLE callback's
  `after_advertisement()` clears it. The watchdog bookkeeping moved out of
  `run()`'s untested locals into a `WatchdogState` value with pure
  transitions (the pattern `apply_advertisement()` already used), which is
  what made the failure simulatable at all -- 4 new tests, all 4 failing
  against the old logic (verified by reverting it). Recovery on the day
  was a reboot, the software reset having failed identically to the
  nightly one. Full write-up in `docs/govee-cigar-monitor.md`.
- Add a dashboard-side data freshness check that owes the collector
  nothing: `compute_data_freshness()` reads the sample timestamps
  `cigar_dashboard` already fetches for its charts and flags all-devices-
  quiet at 15 minutes, single-device-quiet at 60 minutes -- two thresholds
  because a simultaneous silence is an adapter problem while one quiet
  sensor is a battery or range problem, and the banner gives the right
  advice for each. Both thresholds measured against 154 hours of real
  healthy history (zero false alarms in a minute-by-minute simulation),
  and replaying the captured incident data produces the intended banner,
  which would have fired at ~04:20 instead of 17:00. Also collapses the
  banner message strings, previously written once in Python and again in
  the page's JS, into one server-side source of truth. 16 new tests.

## [1.0.48] - 2026-08-22

- Add reboot escalation to `ble_auto_reset.py` -- after
  `REBOOT_AFTER_CONSECUTIVE_FAILURES` (3) failed `hciconfig`-based resets,
  the next action escalates to `sudo reboot` (local, same passwordless
  sudo `ble_nightly_reset.sh` already uses). If the collector is still
  unhealthy `REBOOT_GRACE_PERIOD_MINUTES` (10) after that reboot, the
  script gives up with a clear error rather than rebooting repeatedly
  forever -- the user's explicit call, since a reboot that doesn't fix it
  means an actual hardware fault, not the known transient lockup class.
  8 new tests (41 total for this module) cover every state transition;
  deployed and confirmed live against the real healthy system (no
  unintended reboot). See docs/govee-cigar-monitor.md's "Reboot
  escalation" section.

## [1.0.47] - 2026-08-22

- Fix two real bugs in `ble_auto_reset.py` found after a crash-looping
  `govee-collector` went undetected for over an hour: a crashed process
  produces zero "Collector health: X" log lines (it dies before reaching
  that code), and the original script treated that the same as healthy,
  silently clearing its own failure count instead of escalating. Root
  cause of the ambiguity: `collector.py` never logs an explicit "ok" line
  either, so "no health line" was ambiguous by construction between
  "fine" and "crashed." `service_is_active()` adds `systemctl is-active`
  as an independent second signal to disambiguate correctly. See
  docs/govee-cigar-monitor.md's "2026-08-22" section.
- The actual incident's root cause was a kernel-level Bluetooth HCI
  lockup (below where `hciconfig`/`bluetoothd` operate) -- confirmed only
  a full reboot clears it. Not yet wired into the automated reset path;
  the user granted this session standing permission to reboot
  mrteeny.ardua.lan directly when needed in the meantime.

## [1.0.46] - 2026-08-22

- Docs only: record the infra-side resolution of the flapping-alert
  incident (Grafana switched to `count >= 6 sustained 10m`; `popcorn` was
  a real leftover duplicate Prometheus scrape target from before domus's
  rename, not just a labeling quirk -- removed; the DNS-flakiness lead
  narrowed to the Docker/hassio bridge path specifically, confirmed via
  clean `hassio_dns`/Unbound logs at the exact blip timestamps). See
  docs/automation-health.md's "Flapping alert" -> "Resolution".

## [1.0.45] - 2026-08-22

- Fix the `home_intelligence_automation_upload_errors` alert flapping
  repeatedly overnight -- the exporter's original 30-minute sliding
  lookback smeared any single isolated blip across up to 30 minutes of
  readings, long enough to satisfy a naive "sustained >0 for 10m" Grafana
  alert every time even though nothing was actually still broken.
  `collect.py` now counts errors since the last successful collection (a
  disjoint delta window, persisted via a small state file), with cron
  cadence tightened from 10 to 5 minutes to match. A single blip is now
  visible for at most one collection interval; a genuinely sustained
  problem still triggers correctly, faster than before. See
  docs/automation-health.md's "Flapping alert" section.

## [1.0.44] - 2026-08-21

- Add `govee_collector/ble_auto_reset.py` -- detects `collector.py`'s own
  "stuck" BLE health status (parsed from local `journalctl`, no dependency
  on domus/HA/MQTT reachability) and runs the existing
  `ble_nightly_reset.sh` automatically, with the same tiered backoff shape
  built for `automation_health`'s weather-upload automations if a reset
  doesn't actually clear it. Closes the gap the nightly-only reset left:
  the BlueZ adapter wedged a third time today, mid-afternoon, and needed a
  manual SSH-in to notice and fix.

## [1.0.43] - 2026-08-21

- Add `home_intelligence_automation_upload_collection_timestamp_seconds` to
  `automation_health` -- a unix timestamp updated only on a fully
  successful collection, so Grafana can alert on the collector itself
  going stale (cron dying, `docker logs` failing repeatedly) independently
  of the error-count metric, which would otherwise read as "0 errors, all
  healthy" in exactly that case. Suggested by the infrastructure session
  after wiring up the Grafana alert for the error-count metric, having hit
  the same failure shape with a speedtest metric that week.

## [1.0.42] - 2026-08-21

- Add backoff to the two weather-upload HA automations (Weathercloud,
  Weather Underground/PWSWeather) -- after last night's ~10-hour silent
  outage (see docs/automation-health.md), they now throttle from every
  5-10 min down to every 30 min (1-6h since last success) and then hourly
  (6h+), via a per-automation `input_datetime` "last success" helper and a
  template condition, rather than retrying forever with no backoff.
- Add `automation_health/`, a new cron-driven package that counts recent
  HA automation/rest_command ERROR-level log lines (via `docker logs`,
  since HA's `/api/error_log` 404s on this install) and writes a
  Prometheus textfile-collector metric
  (`home_intelligence_automation_upload_errors`) for the infrastructure
  session's existing Grafana/alerting pipeline. Deliberately never
  captures log message bodies, since one of the watched rest_commands logs
  its account password in plaintext on failure.

## [1.0.41] - 2026-08-20

- Extend the dashboard's outdoor temperature sparkline from 12h to 24h.
  `OUTDOOR_TEMP_HISTORY_HOURS` (`home_dashboard/temp_history.py`) is now
  the single source of truth for the window, used by both the query and
  the on-screen "last Nh" label so they can't drift apart.

## [1.0.40] - 2026-08-18

- Add a Family Room speaker card to the control panel: "Relaxing Music"
  and "Stop" buttons for the Family Room Echo, via the newly-installed
  `alexa_media_player` HACS integration. Uses `media_player.play_media`
  with `media_content_type: custom` -- Amazon's own text-command
  passthrough, confirmed live and from source -- which bypasses Alexa's
  speech recognition entirely, sending the phrase directly instead of
  relying on the device to hear and understand it correctly. Refactored
  the blind-button click handler into a shared `wireActionButtons()`
  helper, reused by the new speaker buttons instead of duplicating it.

## [1.0.39] - 2026-08-18

- Add `Cache-Control: no-store` to both `/control/` nginx locations,
  after a live debugging session where a genuinely-fixed bug (the
  two-press thermostat issue, v1.0.38) still appeared unfixed to the
  user -- confirmed via `curl` that the server was serving the corrected
  code the whole time; neither location had any explicit cache header,
  and the browser tab likely hadn't done a full reload. Closes the whole
  class of "did my fix actually reach the browser" confusion for this
  actively-iterated page. The other three pages were deliberately left
  unchanged -- different regeneration cadence, haven't shown the symptom,
  no reason to apply this on spec.

## [1.0.38] - 2026-08-18

- Fix a real control-panel bug found live: the thermostat +/- and mode
  buttons needed two presses to register one change. Root cause: the
  Nest is cloud-synced (Google's SDM API), so a successful
  `climate.set_temperature`/`set_hvac_mode` call only means HA accepted
  and dispatched the request, not that the thermostat has confirmed the
  change back yet -- the page was re-fetching immediately after every
  POST, racing that lag and reading back the stale pre-change value.
  Fixed by updating the display optimistically from what was just
  successfully requested, with a delayed reconciliation refresh (4s)
  rather than an immediate one. 1 new test locking in the fix pattern
  (259 total across all five packages).

## [1.0.37] - 2026-08-18

- Add target-temperature +/- controls to the control panel's thermostat
  card (`climate.set_temperature`), after the first live pass turned out
  to be missing the obvious other control (mode-only). Also fixed a real
  process gap found the same way: `cigar_dashboard`/`energy_report`/
  `home_dashboard` hadn't been force-regenerated after `control_panel`
  was added to `site_shared.nav.PAGES`, so their nav bars and swipe
  targets were serving a stale 3-page chain until their own cron caught
  up (fast for the 2-minute-cron pages, not yet for `energy_report`'s
  2-hour one) -- force-regenerated all three immediately rather than
  waiting. Blind controls confirmed live by the user through the real
  page: works correctly, subject to the RF hub's own occasional
  flakiness (a partial room-wide command, a reported timeout that still
  landed) -- confirmed as known, pre-existing hardware behavior matching
  HA's own UI and the native app, not a bug to fix here. 6 new tests;
  258 across all five packages.

## [1.0.36] - 2026-08-18

- Add a 4th dashboard page, `control_panel` (`/control/`) -- thermostat
  mode (off/cool/heat) and per-room blind position (open/mid/close for
  Office and Dining) for the Family Room Nest and the 7 `neosmartblinds`
  cover entities. The first thing in this project that writes to Home
  Assistant rather than only reading the recorder database: a new small
  Flask backend (`control_panel/server.py`, systemd-managed, binds
  127.0.0.1 only) holds a long-lived HA token server-side and forwards
  button presses to HA's REST API -- the token never reaches the browser.
  Deliberately doesn't track or display cover position at all: HA's own
  tracking of it is a software estimate with no real physical feedback,
  and was confirmed live to visibly desync from reality after using the
  "mid" button (matching what the user had already noticed in HA's own
  UI). Also confirmed live, from both directions, why the 0%/100% buttons
  use `cover.open_cover`/`close_cover` while only mid uses
  `set_cover_position`: repeated `set_cover_position` calls silently
  no-op after the first one from a given extreme; the dedicated services
  don't have that problem. `site_shared.nav.PAGES` gained a 4th entry --
  the swipe-nav/nav-hide logic added for the first three pages needed no
  code changes to extend to a 4th, just the one new dict entry. 31 new
  tests (mocked HA calls, no real token needed to test); 252 across all
  five packages. Full writeup, including the live findings above, in
  `docs/control-panel.md`.

## [1.0.35] - 2026-08-18

- Remove the light/dark/auto theme toggle entirely (from every page, not
  just defaulted off) -- the site always follows the OS setting now, no
  manual override anywhere. `nav.render_nav_html()` no longer takes a
  `show_toggle` parameter; the toggle's HTML/CSS/click-handling script
  was deleted outright rather than left dead, since no caller would ever
  request it again. `theme.render_theme_bootstrap_script()`'s job changed
  to match: it now actively clears any leftover manual-override value
  from before this change instead of applying it, so nobody who'd
  clicked "Dark"/"Light" earlier stays stuck with no UI left to undo it.
- Hide the nav's link row entirely on touch-capable devices, extending
  `nav.render_swipe_nav_script()` -- prompted by testing swipe-to-navigate
  live and noticing the three pages' nav bars looked inconsistent (the
  kiosk's small corner links vs. the other two's full top bar). Once
  swipe works, the links are redundant on any touch device; hiding them
  (rather than reskinning them small everywhere) resolves the
  inconsistency as a side effect -- nothing shows on any of the three
  pages on an iPad/iPhone. Non-touch visitors (e.g. a laptop browser)
  keep the visible links, since swipe isn't available to them as a
  substitute.
- Fixed this Mac's Xcode setup along the way (`xcode-select` was pointed
  at the command-line-tools path even after a full Xcode install) and
  used the now-working iOS Simulator to actually confirm all of this live
  for the first time this project has been able to: booted an iPad Air
  simulator, loaded all three deployed pages, and confirmed by screenshot
  that the nav is fully hidden on all three and that a real swipe gesture
  navigates correctly in both directions.

## [1.0.34] - 2026-08-15

- Add swipe-to-navigate between the three dashboards (`nav.render_swipe_nav_script`
  in `site_shared`). A horizontal swipe past a threshold does a real page
  navigation to the next/previous page in Home <-> Cigars <-> Energy order
  (not an animated slide -- these stay three separate static pages, no
  wraparound at either end). Included on the kiosk (`home_dashboard`)
  alongside the two browsable pages, unlike the theme toggle, since a
  swipe gesture doesn't cost an on-screen tap target the way a button
  would in that page's hand-tuned layout. 8 new unit tests for the pure
  neighbor-computation logic plus a presence check on each page; every
  script block across all three pages re-verified with `node --check`
  after the change. Deployed and confirmed live via `curl` on all three
  URLs. Not yet verified on a physical device or the iOS Simulator --
  this Mac's Xcode install isn't complete enough for the simulator tool
  to attach; see `docs/site-shared.md`'s "Swipe navigation" section.

## [1.0.33] - 2026-08-14

- Document a real incident in `hardware.md`'s domus section: a Docker
  daemon restart (from an infrastructure-side patch run, deliberately not
  a full host reboot) left `homeassistant` and `app_core_mosquitto`
  stopped for ~47 minutes with no self-healing, since every
  Supervisor-managed container runs with `RestartPolicy: no` by design.
  Traced live, fixed with `ha core restart` / `ha apps restart
  core_mosquitto` (a raw `docker start` left mosquitto with broken
  internal DNS registration). No code changes -- the fleet-wide watchdog
  question is backlogged in `~/Developer/infrastructure`'s `TASKS.md`
  rather than built now, since this was a first occurrence. Also corrected
  a stale note in that project's active patch-management plan, which had
  misattributed the same event to unfinished HA onboarding.

## [1.0.32] - 2026-08-14

- Add a preemptive nightly BLE adapter reset for the Govee cigar-storage
  collector (`govee_collector/ble_nightly_reset.sh`, cron'd 4am
  America/Denver on mrteeny). The BlueZ adapter wedged into a silent
  `org.bluez.Error.InProgress` state a second time (2026-08-10 and again
  2026-08-14), both times with no contending process, confirming this is
  a recurring BlueZ quirk rather than a one-off. Runs the same
  `hciconfig`/`bluetooth`/`govee-collector` restart sequence that fixed
  it live both times, proactively, rather than waiting for the watchdog
  to detect and exhaust retries. Smoke-tested live before relying on the
  schedule: adapter reset cleanly, fresh advertisements confirmed
  flowing within seconds.

## [1.0.31] - 2026-08-13

- Add a staleness alert for the Rocky Mountain Power custom integration,
  mirroring the Govee collector health indicator (`ok`/`stale`/`stuck`
  vocabulary, entities + a dashboard fix-instructions banner). Prompted by
  checking in on RMP's status and finding the July session-poisoning
  incident (11 days silently stale, see `docs/rmp-integration.md`) still
  had nothing to alert on a repeat. New `custom_components/rocky_mountain_power/health.py`
  computes status from `coordinator.last_successful_sync` (pure,
  HA-independent, unit-tested the same way `api.py` already is); new
  `binary_sensor.rocky_mountain_power_sync_problem` and two new `sensor.py`
  entities (`sync_status`, `hours_since_last_sync`) surface it in HA.
  `energy_report` (this integration's dashboard) shows a banner with the
  exact, doc-confirmed fix ("Settings -> Devices & Services -> Rocky
  Mountain Power -> Reload") whenever the sync goes stale/stuck --
  server-rendered only, no client-side redraw needed since this page
  already reloads hourly via `<meta refresh>`. Deployed and verified live:
  all three entities report healthy, banner correctly hidden
  (`display:none`) with an accurate baked-in message rather than a
  leftover "unknown" placeholder text (caught live while spot-checking the
  deploy, not left in). 12 tests in the RMP integration's own suite, 104
  in `energy_report`'s.

## [1.0.30] - 2026-08-08

- Add shared cross-page navigation, light/dark/auto theming, and PWA scope
  correctness across all three dashboards (`home_dashboard`, `cigar_dashboard`,
  `energy_report`) via a new `site_shared` package (theme.py, nav.py --
  pure Python source, no new nginx/cron/bind-mount infrastructure; an
  earlier draft proposed shared PWA static-asset serving and was cut once
  it became clear only `home_dashboard` should ever be independently
  installable). `energy_report` gained a dark palette for the first time
  (previously light-only); all three now redraw chart colors on theme
  change via a `themechange` event (Chart.js instances named for
  `.update()`, hand-rolled SVG charts read `getComputedStyle` and
  re-render from cached last-applied data). `home_dashboard`'s manifest
  `scope` changed from `"."` to `"/"` so in-app nav doesn't drop out of
  standalone mode on Chrome/Android; kiosk decision (confirmed with the
  user) keeps that page's nav to page-links only, no interactive toggle,
  positioned as a fixed corner element so it doesn't disturb the
  hand-tuned vh/vw kiosk layout. New, this-time-committed
  `home_dashboard/generate_pwa_icons.py` closes a real gap found while
  building this: the original icon generator was never committed, only
  its output survived. Confirmed zero infrastructure drift after the
  fact (`docker inspect ha-proxy` binds byte-for-byte unchanged). 201
  tests passing across all four packages. Full writeup in
  `docs/site-shared.md`.

## [1.0.29] - 2026-08-08

- Add a visible collector-health indicator for the Govee cigar-storage
  monitor: 3 new diagnostic HA entities
  (`binary_sensor.govee_collector_problem` + status/duration sensors,
  grouped under their own "Govee Collector" device via a new
  `govee/collector/health` MQTT topic) distinguish "still retrying
  automatically" from "stuck, needs a human" -- the 1.0.28 watchdog fixed
  the common silent-stall case but gave no visibility into the harder
  adapter-lockup case. The `cigar_dashboard` page now shows a red banner
  at `/cigars/` whenever there's a problem, with the exact manual
  `hciconfig`/`bluetooth` reset commands printed directly in the banner --
  no doc-digging needed in the moment. A gap/unavailable state is treated
  as a problem too, not silently hidden. 16 new tests (47 in
  `govee_collector`, 23 in `cigar_dashboard`, 70 total).

## [1.0.28] - 2026-08-08

- Fix a real reliability gap in the Govee cigar-storage collector (1.0.27),
  found live the morning after deployment: BLE advertisement delivery can
  silently stop while the systemd service keeps running and stays
  MQTT-connected -- no crash, no error, just no more data, undetected for
  ~8 hours. Root cause not directly provable (a journald gap on mrteeny
  covered the actual failure window), but strong circumstantial evidence
  points to a second independent BLE-scanning script left running
  overnight contending for the one adapter -- recovering the collector
  required a real `hciconfig`/`bluetooth` adapter reset, and the restart
  attempt itself failed first with the textbook BlueZ contention error
  (`org.bluez.Error.InProgress`). Added a self-healing watchdog
  (`is_stale()`/`should_attempt_restart()`, both pure and unit-tested):
  if no real advertisement lands within 3 minutes, the collector restarts
  its own BLE scan session automatically, well inside the 5-minute HA
  `expire_after` window. 7 new tests (34 total in `govee_collector`).

## [1.0.27] - 2026-08-07

- Add cigar-storage environment monitoring: 3 Govee H5075 BLE
  thermo-hygrometers (wineador/drybox/desk), scanned by a new Raspberry Pi
  (`mrteeny`) running the new `govee_collector` package as a systemd
  service, publishing to a newly-installed Mosquitto MQTT broker (HA
  add-on) via HA's native MQTT Discovery -- 12 auto-created sensor
  entities (temp/humidity/battery/signal strength x 3 devices), with
  LWT + `expire_after` staleness handling verified live (stop/restart the
  collector, watched entities flip unavailable and recover). New
  `cigar_dashboard` package (mirrors `home_dashboard`'s architecture) at
  `/cigars/`: current readings plus 7-day humidity/temperature history via
  two multi-series charts. First package in this repo to deploy to a host
  other than domus. Full architecture, real findings (Supervisor API
  quirks, an MQTT-anonymous-access gotcha, an MQTT-discovery `object_id`
  gotcha), and setup steps in `docs/govee-cigar-monitor.md`.

## [1.0.26] - 2026-07-29

- Replace the Tesla WiFi-arrival `ping` sensors with ARP-based ones: found
  live that Teslas never answer ICMP echo at all, even fully awake and
  actively online (confirmed via pfSense's own ARP table and `pf` state
  table showing a live, connected car while `ping` got 100% loss from both
  the gateway and domus) -- so the `tesla_carport_arrival_refresh`
  automation had silently never fired since being added in 1.0.25, despite
  looking correctly configured. New `command_line` binary sensors
  (`binary_sensor.carport_jim_s_tesla_arp` / `..._irina_s_tesla_arp`, 60s
  poll) read presence from pfSense's live ARP table instead, over a
  dedicated SSH account (`ha-arp-monitor`) whose key is restricted to a
  single forced command (`arp -an`) via `authorized_keys` -- full
  writeup of the setup gotchas (account-lock privilege requirement,
  `authorized_keys` regeneration on GUI save) in hardware.md. Automation
  updated to trigger off the new sensors; old `ping` sensors left in place
  pending manual cleanup via Settings > Devices & Services.

## [1.0.25] - 2026-07-29

- Fix a real reliability gap in the carport temperature feature (1.0.24),
  found live after deployment: HA's Tesla Fleet integration polls the cloud
  API roughly every 10 minutes, and a Tesla can fall fully asleep in that
  same window right after parking -- freezing its last-known (sometimes
  still mid-drive) GPS position until something wakes it again. Confirmed
  directly: a car showed "parked in the carport" while its actual last
  fix was several blocks away. There's no reliable way to react to "just
  parked" after the fact (an accurate GPS position arrives together with a
  parked-status cloud update, or not at all before sleep) -- fixed instead
  with a fully independent, local, near-instant signal: each Tesla's Wi-Fi
  connecting to the home network (a `ping` binary_sensor per car, added via
  HA's UI since `ping` isn't YAML-configurable in current versions, against
  a DHCP-reserved IP found from the real MAC address on each car's own
  Wi-Fi Diagnostics screen -- confirmed by MAC-vendor lookup against
  "Tesla, Inc.", not guessed from ARP-table circumstantial evidence, which
  produced a randomized-MAC false positive first). A new automation
  (`tesla_carport_arrival_refresh`) reloads the Tesla Fleet integration two
  minutes after either sensor connects, forcing a fresh poll while the car
  is still awake.
- Add a 1-hour staleness cutoff to `get_current_gated_temperature()`: a
  reading older than that (the car's been asleep a while, with no way to
  refresh without waking it routinely and draining its battery) is now
  excluded rather than shown as if it were current -- the same "no data
  beats wrong data" convention as everywhere else in `ha_recorder.py`.
  5 new tests (152 total across both packages).
- Home dashboard: move the carport temperature reading next to the main
  outdoor temperature (smaller font, "Carport NN°") instead of stacked
  underneath the condition text, per feedback after seeing it live.

## [1.0.24] - 2026-07-28

- Add a second, independent outdoor-temperature source: the south side /
  carport, derived from whichever Tesla's own `outside_temperature` sensor
  is currently parked there (gated by a new HA "Carport" zone), alongside
  the existing north-side Eve Weather reading -- which runs ~10°F warm from
  patio radiant heat, confirmed empirically (91°F vs. ~80°F on a nearby
  parked Tesla; converged to within a couple degrees when the Eve sensor
  was temporarily moved to the shaded carport). New
  `get_device_tracker_zone_intervals()` and `get_gated_temperature_samples()`/
  `get_current_gated_temperature()` in `energy_report/ha_recorder.py` do the
  zone-membership reconstruction and presence-gated averaging in Python
  (not an HA template sensor), so the logic gets full unit-test coverage;
  reused by both `energy_report`'s TOU chart (a second line on the existing
  "Outdoor temperature vs. usage" chart) and `home_dashboard` (a small
  annotation under the hero temperature, shown only while a car's actually
  parked there). 26 new tests across both packages (147 total), including
  the anchor-at-window-start behavior needed for a car parked since before
  a report's window opens -- a real gap in how the existing
  `get_binary_sensor_intervals()`-style interval reconstruction handles
  state already in effect before a query window, worked around here rather
  than changing that already-relied-upon existing function's behavior.

## [1.0.23] - 2026-07-28

- Correction/completion of the 1.0.22 DNS fix: **disabling Wi-Fi on domus
  was the wrong fix**, and caused a real regression -- it broke
  connectivity to Matter-over-Thread devices (e.g. the Eve Weather sensor)
  entirely, since domus only gets a route to the Thread mesh's IPv6 prefix
  via Wi-Fi's own Router Advertisements (confirmed: with Wi-Fi off,
  `ip -6 route` had no route to the mesh prefix at all and `ping6` failed
  outright with "Network is unreachable"; the Matter server's own
  `ENETUNREACH` errors traced directly back to this, not a stale-cache or
  address-change issue as first suspected). The actual root cause of the
  original DNS flakiness was pfSense's DHCP server handing out an extra,
  occasionally-unreliable DNS server (`192.168.128.3`) alongside the
  primary one -- fixed at the DHCP server itself, which makes running both
  Ethernet and Wi-Fi simultaneously safe again (both interfaces now agree
  on a single resolver). Wi-Fi re-enabled; Matter server restarted once the
  route was actually back, and the Eve Weather sensor confirmed reporting
  live data again. See `hardware.md`'s domus section for the permanent
  operational notes this surfaced.

## [1.0.22] - 2026-07-28

- Fix a real production bug in the LG TV Alexa integration: `media_player.tv`
  (the Universal Media Player wrapper) only explicitly declared `turn_on`,
  relying on implicit passthrough to the underlying `webostv` entity for
  everything else. That passthrough support turned out to depend on the
  child's *live* supported features -- so whenever the TV was fully off
  (and the underlying entity correctly went `unavailable`, its normal
  behavior), `media_player.tv` lost `turn_off` support entirely and "Alexa,
  turn off the TV" failed outright with `ServiceNotSupported` instead of a
  harmless no-op. Fixed by explicitly declaring `turn_off`, `volume_mute`,
  `volume_set`, and `select_source` the same way `turn_on` already was;
  `media_play`/`media_pause`/`media_stop` added proactively for the
  identical reason, closing the same latent gap before it caused the same
  bug for "Alexa, pause the TV."
- The TV's IP address changed twice (no DHCP reservation existed): HA's own
  SSDP-based auto-discovery silently caught the first change, but the
  second needed a manual integration Reconfigure. Fixed for good with a
  DHCP static mapping on pfSense (`192.168.128.111`).
- Add a dedicated "Media" HA dashboard (new sidebar entry, a
  `media-control` card for `media_player.tv`) so the TV can be controlled
  from HA's own UI directly, not just via Alexa.
- Fix chronic, intermittent DNS resolution failures on domus (recurring
  `Cannot connect to host ... [Timeout while contacting DNS servers]`
  errors affecting Tesla Fleet, weather-upload automations, and anything
  else calling out to an external host) -- root cause was domus having both
  Ethernet and Wi-Fi connected simultaneously, each with its own default
  route and, critically, each resolving to a *different* DNS server
  (`systemd-resolved` was aggregating both into `/etc/resolv.conf`,
  producing inconsistent results depending on which got queried). The
  Wi-Fi connection (to "Comanche") was a leftover with nothing depending on
  it -- domus is wired-only per `hardware.md` and Ethernet was already the
  preferred route. Disabled via HA's own Settings -> System -> Network;
  confirmed clean afterward (single default route, single resolver, and a
  25-request burst against every previously-failing host came back fast
  with no timeouts).

## [1.0.21] - 2026-07-27

- Add native Alexa Smart Home support for the family room LG webOS TV
  (55UM7300AUE): "turn on/off the TV," "mute the TV," and per-app launching
  for Netflix/Plex/Prime Video/Apple TV/YouTube TV/antenna now work via Home
  Assistant's local `webostv` integration plus HA's free, self-hosted Alexa
  Smart Home Skill -- not Nabu Casa, not LG's own unusable cloud skill.
  `media_player.tv` (a Universal Media Player) wraps the real `webostv`
  entity to add a working `turn_on` via Wake-on-LAN, which the underlying
  integration doesn't support on its own; seven scripts handle per-app
  launching, exposed to Alexa as scenes. New `alexa_smart_home_bridge/`
  package (AWS Lambda, 9 passing tests) bridges Alexa's directives to HA's
  API; the Lambda, IAM role, and Alexa skill (endpoint + account linking)
  are deployed/configured. Required a public-reachability change in the
  `infrastructure` repo (handoff in `docs/infra-handoff-alexa-lg-tv.md`),
  now complete -- `domus.ardua.com` is publicly reachable through the
  existing local `ha-proxy`, no HA-side proxy-trust config needed.
  Found live, not anticipated going in: Alexa's own built-in recognition of
  major media/content brand names intercepts scene names that exactly match
  one (Netflix, Plex, Prime Video, YouTube TV, and "Live TV") regardless of
  phrasing, before the request ever reaches HA -- fixed by renaming those
  five scenes to a "___ Mode" pattern; "Apple TV" was unaffected and kept
  its original name, with an added "Apple Mode" alias script for naming
  consistency. Verified end-to-end with real Alexa voice commands for every
  target phrase. Full writeup in `docs/alexa-lg-tv.md`.

## [1.0.20] - 2026-07-25

- Harden the Rocky Mountain Power integration against a real production
  incident: a stale login session that couldn't self-heal on its own,
  causing the archive to silently stop updating for 11 days until a
  manual integration reload fixed it (with unchanged credentials,
  confirming the session -- not the password -- was the problem).
  `_invalidate_session()` now actually discards the HTTP session, crypto
  handshake state, and cached agreement, rather than only setting a flag
  that let every subsequent poll keep retrying on the same poisoned
  session. `_login()`'s own failure paths now call it too, so a failed
  login itself (not just a later mid-session failure) guarantees the next
  scheduled poll starts genuinely fresh. Added mocked unit tests
  (`custom_components/rocky_mountain_power/tests/test_api.py`) --
  previously this component had no automated test coverage at all.

## [1.0.19] - 2026-07-23

- Button-up-the-house warning: split the sub-label onto two lines
  ("Outside is warmer" / "Button up the house") instead of one dash-joined
  line -- there's plenty of room in the card for it.

## [1.0.18] - 2026-07-23

- Add a "button up the house" warning: when the A/C is off and it's
  gotten warmer outside than in (free overnight cooling turning into free
  heating), the Indoor card's temperature and sub-label turn red with an
  actionable message. Computed server-side (`_should_button_up_house()`,
  unit-tested) rather than in client JS, with a tunable 1°F margin to
  avoid flicker from sensor noise right at the crossover point.

## [1.0.17] - 2026-07-21

- Move the Eve Weather battery indicator from under the outdoor temp (now
  dead center of the hero row) to a fixed, unobtrusive spot in the page's
  bottom-right corner.

## [1.0.16] - 2026-07-21

- Sun card: dropped the redundant "Sun" label and enlarged the sunrise/
  sunset icons (`min(7vw,40px)` -> `min(11vw,64px)`) -- at the old size the
  only visual difference between the two (a small up/down notch in the
  horizon line) was too subtle to read at a glance.

## [1.0.15] - 2026-07-21

- Home dashboard layout tweaks: more top margin, outdoor temperature moved
  to the middle of the hero row (between the rain/humidity stats and the
  clock), and the Sun card now shows sunrise/sunset icons with the times
  underneath instead of one combined text value.
- Found and fixed a real bug while adding the sunrise/sunset icons: their
  vendored artwork crops the sun via an internal SVG `<mask>`, which
  silently fails to apply when referenced from inside a `<symbol>`
  instantiated via `<use>` in this page's icon sprite. Fixed by baking the
  horizon crop directly into the icon geometry instead of relying on
  `<mask>`/`<clipPath>`. The same latent bug likely affects
  `partly-cloudy-day/night` and `thunderstorms-day/night` too, just
  invisibly (a cloud shape drawn on top happens to cover the same region) --
  flagged in docs/home-dashboard.md as a known risk, not yet fixed there.

## [1.0.14] - 2026-07-21

- Turn the home dashboard into an installable PWA: "Add to Home Screen" on
  the iPad now launches standalone (no Safari chrome), via a web app
  manifest and Apple-specific meta tags -- no service worker, since iOS
  standalone display doesn't need one and this page already handles
  offline/fetch-failure gracefully. A sun-glyph app icon (matching the
  vendored "clear-day" icon's amber tone) is generated once via a local
  Pillow script and written as real PNG files every cron run (not `data:`
  URIs, to avoid a known Mobile Safari `apple-touch-icon` reliability
  quirk). No deploy.sh/nginx changes needed -- confirmed live via `curl`.

## [1.0.13] - 2026-07-21

- Fill the empty space between the outdoor temp and the clock with chance
  of rain and outdoor humidity, sized to match the clock's font. Both
  reuse data already present in `data.json` (outdoor humidity, and the
  first forecast period's precipitation probability as "now") -- no new
  backend fields needed.

## [1.0.12] - 2026-07-21

- Replace the home dashboard's NWS-hotlinked forecast icons with a locally
  vendored set (Meteocons, flat style, MIT licensed) -- confirmed usable
  after the user pointed at meteocons.com and picked "flat" from a 4-style
  comparison. Icons are embedded once as an SVG `<symbol>` sprite in
  `index.html`; the forecast strip references them by id, so the 60-second
  `data.json` refresh only ever carries a small category string.
- Added `home_dashboard/weather_icons.py` to map NWS's forecast-icon
  condition codes to the vendored icon set, per NWS's own recommendation
  for their deprecated `/icons` endpoint ("map codes to custom graphics
  locally"). Found and fixed two real bugs while wiring this up against
  live data: NWS's actual API returns condition-code orderings
  (`tsra_sct`, `tsra_hi`) that don't match its own documented vocabulary
  (`scttsra`, `hi_tsra`), and a URL-parsing bug where the `icons` path
  segment was being classified as a spurious condition code, silently
  outranking real "clear"/"partly-cloudy" results in the severity ranking.
  Both were silently turning every non-cloudy forecast period into
  "cloudy" until caught by comparing against real NWS API responses.
- Added x/y axis labels (time and temperature) to the 12-hour outdoor
  temperature sparkline, per user feedback.

## [1.0.11] - 2026-07-21

- Home dashboard visual updates based on real usage feedback: swapped the
  clock and outdoor-temp hero positions (clock now smaller, secondary);
  added the Eve Weather sensor's own battery percentage; added NWS's own
  per-period condition icons to the forecast strip; added a 12-hour
  outdoor-temperature sparkline (client-side rendered from `data.json`,
  since the page never reloads itself after first load).
- Confirmed the actual iPad is stuck on iPadOS 15.8.8, below the 16.4
  Wake Lock API threshold -- added the NoSleep.js-style silent looping
  video fallback (a 1.7KB base64-embedded clip) for pre-Wake-Lock Safari.
- Fixed the same rsync `--delete`-deletes-`cron.log` bug (previously found
  and fixed in `energy_report/deploy.sh`) in `home_dashboard/deploy.sh`,
  which hadn't carried the same exclude over when first written.

## [1.0.10] - 2026-07-21

- Add `home_dashboard/`, a cron-generated home dashboard replacing an aging
  iPad's Carrot Weather app: Eve Weather outdoor temp, Nest indoor temp/
  setpoint, NWS forecast highs/lows and rain timing, sunrise/sunset, a live
  clock, and an A/C+EV usage-today estimate. Deployed live at
  `/dashboard/`. See `docs/home-dashboard.md` for the full writeup,
  including two real surprises hit along the way: `sun.sun`'s attributes
  are never persisted to HA's recorder DB, and domus's apt-installed
  `astral` is a much older major version with a completely different API
  than initially developed against.
- Added `get_latest_state()` and `get_latest_attributes()` to
  `energy_report/ha_recorder.py` -- small, generic reads shared by both
  packages now that `home_dashboard` imports `energy_report` as a sibling.

## [1.0.9] - 2026-07-21

- Switch the TOU report's outdoor-temperature source from NWS (nearest
  station) to a physical Eve Weather sensor mounted at the house
  (`sensor.eve_weather_20ebs9901_temperature`), commissioned via Matter
  multi-admin sharing from Alexa. A plain `sensor` entity rather than a
  `weather` entity, so this reads via `get_numeric_sensor_samples()`
  instead of `get_weather_temperature_samples()`.

## [1.0.8] - 2026-07-18

- Fix the "Data as of" header timestamp showing UTC instead of local time
  -- it's derived from the archive's `fetched_at` field (stored in UTC) and
  was never converted before display, unlike the footer's "Generated"
  timestamp which already used local time correctly.

## [1.0.7] - 2026-07-17

- Add and configure HA's built-in NWS (National Weather Service) integration
  on domus (station KSLC), and switch the TOU report's outdoor-temperature
  chart to read from it instead of Met.no -- NWS reports a real METAR/ASOS
  ground-station observation for "current conditions," while Met.no is a
  pure forecast-model value with no station feed.
- Documented a planned domus relocation (basement -> family room) in
  hardware.md, and a physical outdoor weather sensor (e.g. Eve Weather) in
  roadmap.md Phase 3, both blocked on Thread border router availability.

## [1.0.6] - 2026-07-17

- Add an "Outdoor temperature vs. usage" chart to the TOU report, comparing
  daily average outdoor temperature (from `weather.forecast_home`'s
  `temperature` attribute) against total daily usage and A/C-specific usage,
  both in kWh (tooltip also shows the A/C bar's equivalent runtime hours).
- New `get_weather_temperature_samples()` in `ha_recorder.py`, reading a
  weather entity's `temperature` attribute via `state_attributes` (weather
  entities store condition strings in their `state` column, not the
  reading itself).

## [1.0.5] - 2026-07-16

- Add a "Total" line to the usage breakdown chart's tooltip (sum of A/C, EV,
  and other/baseline for that day), via Chart.js's `tooltip.callbacks.footer`.
- Fix `deploy.sh`: its rsync `--delete` was deleting domus's `cron.log` on
  every redeploy since it wasn't excluded like `output/` was -- discovered
  when this deploy wiped the log. Added `--exclude 'cron.log'`.

## [1.0.4] - 2026-07-16

- Regenerate the TOU report every 2 hours instead of once daily, so it
  isn't a full day stale whenever it happens to run before RMP's own
  archive updates for that day. (Root cause of the staleness this was
  fixing: domus's OS clock was set to Europe/London instead of
  America/Denver, shifting cron's actual fire time by 7 hours from what
  was intended -- fixed at the OS level separately; this change makes the
  report robust to that kind of clock/scheduling drift regardless.)

## [1.0.3] - 2026-07-15

- Rename the TOU report's "Difference" KPI card to "Estimated TOU Penalty"
  or "Estimated TOU Savings" depending on sign, and color the value red
  (cost) or green (savings) to match the sensitivity table's convention.

## [1.0.2] - 2026-07-15

- Show units (kWh) in the TOU report's chart tooltips, matching the y-axis
  labels (Chart.js doesn't apply an axis tick formatter to tooltips
  automatically).

## [1.0.1] - 2026-07-15

- Right-align the TOU report's sensitivity table "Annual Impact" header to
  match its already-right-aligned data cells.

## [1.0.0] - 2026-07-15

Baseline release, capturing everything already deployed and in active use
on domus:

- Custom Rocky Mountain Power Home Assistant integration
  (`custom_components/rocky_mountain_power/`) — reverse-engineered Azure B2C
  auth and client-side RSA-4096/AES-GCM request encryption, hourly usage
  imported as HA external statistics plus a raw JSON archive. See
  [docs/rmp-integration.md](docs/rmp-integration.md).
- Daily Energy Story dashboard (apexcharts-card) combining RMP power,
  temperature, A/C, and EV charging on one full-width panel view.
- RMP Standard-vs-Time-of-Use cost comparison report (`energy_report/`) — a
  cron-generated static HTML report disaggregating usage into A/C, EV
  charging (per car), and baseline load, comparing observed/projected costs
  under both rate plans, and a per-lever sensitivity table (e.g. delaying EV
  charging, reducing on-peak A/C runtime). Deployed to domus, served via
  nginx at `/energy-report/`. See [docs/tou-report.md](docs/tou-report.md).
