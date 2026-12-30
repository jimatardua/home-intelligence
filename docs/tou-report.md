# RMP Standard vs. Time-of-Use cost report

A cron-generated static HTML report (`energy_report/`) that answers a
concrete financial question: is it worth switching from RMP's standard
tiered rate to their opt-in Time-of-Use (TOU) rider, given our actual usage?

## Why this exists

The [RMP integration](rmp-integration.md) and the Daily Energy Story
dashboard give real hourly usage, A/C runtime, and EV charging data in Home
Assistant -- but the actual decision this data needs to support ("should we
switch rate plans?") is a financial one with real assumptions and caveats
that deserve to be shown, not a live dashboard tile. HA is the data
collection layer only; this report is generated separately, the same way
`~/Developer/infrastructure` generates its speedtest/bandwidth dashboards:
a self-contained stdlib Python script reads the data, renders a static
Chart.js HTML page, cron regenerates it every 2 hours, nginx serves it.

## Confirmed tariff data (RMP Schedule 1, Utah)

Two versions apply to this project's data (which starts 2026-07-11):

| | Dec 1, 2025 -- Aug 9, 2026 | From Aug 10, 2026 |
|---|---|---|
| Source | Second Revision of Sheet 1.2 | Third Revision of Sheet 1.2 (filed Aug 5, 2026, Docket 26-035-T08) |
| Standard, Jun-Sep (first 400 / above) | 9.3199 / 12.0130 ¢ | 9.8332 / 12.5263 ¢ |
| Standard, Oct-May (first 400 / above) | 8.2477 / 10.6309 ¢ | 8.7020 / 11.0852 ¢ |
| TOU, Jun-Sep (on / off-peak) | 32.0834 / 7.1296 ¢ | 33.6173 / 7.4705 ¢ |
| TOU, Oct-May (on / off-peak) | 28.3924 / 6.3094 ¢ | 29.7498 / 6.6111 ¢ |

The customer charge ($12.00, Sheet 1.1), the 400 kWh threshold, the
seasons and the on-peak window are unchanged. The detail below describes
the Dec 1, 2025 version as first transcribed.

### As first transcribed (effective Dec 1, 2025)

Read directly from RMP's PSC-filed tariff PDFs, not a secondhand summary.
Both plans share a $12.00/month customer charge (single-family,
single-phase).

**Standard (current) plan** -- tiered, billed per calendar month:
- Jun-Sep: 9.3199 cents/kWh first 400 kWh, 12.0130 cents/kWh above 400
- Oct-May: 8.2477 cents/kWh first 400 kWh, 10.6309 cents/kWh above 400

**TOU option** (opt-in rider, same schedule) -- no usage tiers, pure per-hour
on/off-peak classification:
- On-peak: 6:00pm-10:00pm, Mon-Fri, excluding 8 named holidays (with
  Friday/Monday observance shift for a holiday landing on a weekend)
- Off-peak: everything else
- Jun-Sep: 32.0834 cents/kWh on-peak, 7.1296 cents/kWh off-peak
- Oct-May: 28.3924 cents/kWh on-peak, 6.3094 cents/kWh off-peak
- RMP guarantees TOU won't cost more than 10% more than standard billing in
  the first 12 months (credited back) -- a real risk cap, footnoted in the
  report rather than simulated.

RMP's own EV-specific TOU pilot (Schedule 2E) is a dead end: closed to new
enrollment since April 2025, and its terms auto-migrated existing enrollees
to this same Schedule 1 TOU rider on Dec 1, 2025. Only these two plans
exist to compare.

**Tariffs are versioned, not static.** The energy-charge sheet actually read
is itself a "Second Revision... Canceling First Revision" -- RMP has already
revised these exact rates once, and did again on Aug 10, 2026 (table above). `tariffs.py` holds a dated
registry (`TARIFF_VERSIONS`, each entry with its own `effective_start`), and
every billing calculation looks up whichever version was actually in effect
for the hour being billed via `tariff_for_date()` -- never "whatever's
current." A future rate change is a new registry entry, not a rewrite that
would silently reprice historical data.

A/C estimated draw when running: **~5.8 kW**, from the Lennox XC14-060
condenser's own nameplate (compressor RLA 26.4A + fan FLA 1.8A = 28.2A at
230V x ~0.9 assumed power factor) -- a deliberate choice over statistical
estimation from usage spikes.

## Design decisions

**Three tiers of claim, not one blended number** -- honest at any data
volume:
1. **Observed** -- cost for the exact hours of data collected so far under
   both plans, zero scaling. Always true regardless of data volume. The
   top KPI cards themselves have a second, independent toggle for this
   tier: **Cumulative** (every day ever collected, the original behavior)
   vs. **Latest month** (the same zero-scaling principle applied to just
   the most recent calendar month present in the data). "Latest month"
   deliberately means the newest month actually *in the archive*, not
   `date.today()` -- RMP sync has gone silently stale for days at a time
   before (see [rmp-integration.md](rmp-integration.md)'s "Real incident",
   an 11-day outage caught only by a human noticing), and wall-clock
   "today" could show a KPI card for a month with zero data if a stale
   sync straddles a month boundary. Both toggle values are equally
   unscaled/honest; this toggle only changes the window, not the tier.
2. **Projection** -- daily-average scaled to month/year, only for a season
   actually observed. Explicitly shows "insufficient winter data" rather
   than applying winter rates to a summer usage pattern. Not to be
   confused with the "Latest month" KPI view above -- that's the real,
   unscaled month-to-date number; this tab scales a partial month up to a
   projected full 30.44-day month.
3. **Data maturity badge** -- `<14 days` = insufficient, `14-60 days` =
   early/single-season signal, `60+ days spanning both seasons` = real
   seasonal comparison. Same script, stronger output as data accumulates.

**Sensitivity table, not one number** -- a set of independent, named
"what if I changed X" levers (`sensitivity.py`), each recomputing TOU cost
holding everything else at its actually-observed value, so rows are
independently interpretable rather than additive:
- Delay each car's EV charging to off-peak (per car) -- best-case/upper-
  bound; doesn't validate the car is actually home during the hypothetical
  off-peak window. Reports "no on-peak charging observed yet" for a car
  rather than a misleading "+$0."
- Reduce on-peak A/C runtime by 10% -- reprices the nameplate-based A/C
  estimate as if on-peak runtime were cut by that percentage.
- Two **pending** levers -- "dishwasher after 10pm" and "shift dryer" --
  listed but unimplemented, since neither appliance has any monitoring
  today (no smart plugs, no circuit-level data). Tied to the already-
  planned Emporia Vue whole-home monitor (`roadmap.md` Phase 3); adding a
  real lever later is one new function plus one registry entry.

Each lever is a saving *within* TOU (TOU as used vs. TOU with the change),
not a saving against the standard plan. The report says so under the table.

**Month by month: standard vs. TOU** (`plan_comparison.py`, added in
v1.0.67) answers the switching question directly. For each calendar month
of data it shows the kWh, the car charging that fell in TOU's on-peak window,
and three totals (customer charge included, no taxes or fees): the standard
plan, TOU as the house actually used it, and TOU with every bit of charging
moved off-peak (`shift_ev_to_offpeak` over every EV key, both cars and
unattributed metered charging). A last column shows what that saves against
the standard plan, red with a minus when TOU costs more. Partial months are
labelled with their day count and priced as observed, never scaled. On a
phone (under 500 px) the kWh, on-peak kWh and "TOU as used" columns drop out
(the note and the KPI cards carry them) so the rest fits at 375 px.

**Decided 2026-12-30: staying on the standard plan.** Jim judged the savings
negligible (Jul 11 - Dec 28, before taxes: about $28 as the cars actually
charged, $68 if every charge had waited for off-peak) and turned off the
cars' off-peak schedule. They now charge whenever they're plugged in, so
expect more on-peak charging in the table from here on. Even with the
schedule on, 160 kWh had landed on-peak. The note under the table states the
on-peak kWh and what it would cost on TOU; the off-peak column is TOU's best
case.

**Load disaggregation is a residual, not three independently-measured
numbers**: `other/baseline = total - A/C - EV`. Neither A/C nor EV charging
is separately metered, so "other" absorbing any data-gap mis-attribution is
the conservative, correct behavior -- not a bug.

**Outdoor temperature vs. usage chart** correlates daily average outdoor
temperature against total usage and A/C-specific usage (both in kWh, on the
same axis -- A/C runtime hours is shown as a tooltip aside rather than a
third chart axis, since it's a fixed multiple of A/C kWh under the constant-
draw model).

The temperature source went through three iterations, each a genuine
accuracy upgrade, not just a config change:
1. **Met.no** (`weather.forecast_home`, HA's built-in default) -- a pure
   forecast-model value with no ground station feed (confirmed via its
   config entry and API design). Weather entities store a condition string
   ("sunny") in their own `state` column, not the reading itself, so this
   required reading `state_attributes` directly
   (`get_weather_temperature_samples()` in `ha_recorder.py`).
2. **NWS** (National Weather Service, `weather.nws_..._kslc`, station
   KSLC) -- a real METAR/ASOS station observation (visible in its own
   attributes, e.g. a `visibility` field Met.no doesn't report), just from
   the nearest station rather than the house itself. NWS's config flow
   validates the station live against the real NWS API rather than being
   purely offline-configurable; set up by replicating that same validation
   call (`pynws.SimpleNWS.set_station()`) before constructing the config
   entry by hand.
3. **Eve Weather** (`sensor.eve_weather_20ebs9901_temperature`) -- a
   physical sensor mounted outside the house itself, the final and most
   accurate source: a genuine at-the-house measurement rather than a
   model or a nearest-station reading. Matter-over-Thread, commissioned to
   Alexa (the Echo Studio's Thread border router) and shared into Home
   Assistant via Matter's multi-admin support -- a config-entry-free path
   for adding it to HA. It's a plain `sensor` entity (its own `state`
   column holds the reading directly), not a `weather` entity, so this
   reads via the ordinary `get_numeric_sensor_samples()` rather than the
   attribute-based reader the two weather-entity sources needed.

Historical temperature data only exists from whenever whichever source was
actually in place at the time -- earlier report dates than a given source's
setup will show a temperature gap for that source, same gap-aware handling
as everywhere else in this report.

**A second, independent temperature source: south side / carport, from the
Tesla's own sensor.** The Eve sensor above runs noticeably warm -- confirmed
live (91°F vs. ~80°F on a Tesla parked nearby) -- because it picks up
radiant heat reflected off a nearby concrete patio on the north side. The
carport (south side) gets no direct sun; empirically confirmed as a good
ambient proxy by temporarily moving the Eve sensor there and getting a
reading within a couple degrees of the parked car. Rather than moving
hardware permanently, this reuses data already available: both Teslas
already report their own `outside_temperature` via the existing Tesla Fleet
integration, gated by a new HA `zone` ("Carport") so only a reading from a
car that's actually parked there counts.

The gating/averaging logic (average both cars if both are present, use
whichever one is if only one is, a gap if neither is) lives in
`ha_recorder.py`'s `get_gated_temperature_samples()` -- deliberately in
Python, not an HA-side template sensor, so it gets the same unit-test
coverage as everything else here (`get_device_tracker_zone_intervals()`
reconstructs zone-membership spans the same way `get_binary_sensor_intervals()`
reconstructs on/off spans; both anchor on the state already in effect at
the window's start, not just changes strictly inside it, so a car parked
since before the report's window opened is still correctly recognized).

Shown as a second line on the same chart (own color, sharing the existing
`y1` axis), not blended into the north-side reading -- they're measuring
genuinely different things. **Daily averages here are a plain mean of
whatever event-driven samples exist that day, not duration-weighted** -- a
day a car arrives at 6pm shows an average built from only a few evening
samples, which can read as more confident than it actually is.

**A real reliability gap found after deployment, and its fix.** HA's Tesla
Fleet integration polls the cloud API on roughly a 10-minute cadence
(measured directly from the live recorder DB, not assumed). Teslas commonly
fall fully asleep within about 10-15 minutes of parking to save the 12V
battery -- so there's a genuine race: if a drive happens to end shortly
after a poll fires, the car can go fully asleep before the *next* poll
lands, and that poll then just returns the vehicle's last-known (possibly
still mid-drive) position rather than a live check, since polling a
sleeping vehicle for detailed data doesn't itself force a fresh GPS fix.
Confirmed live: a car reported "parked in the carport" while its actual
last-known GPS position was several blocks away, mid-drive, frozen at the
moment it fell asleep.

There's no reliable way to react to "the car just parked" after the fact --
by the time a poll would observe that status, an accurate GPS position
would already be in the same response (or, in the failure case above,
never arrives at all before sleep). The fix instead uses a completely
independent, local, near-real-time signal: each Tesla's Wi-Fi connecting to
the home network. A `ping` binary_sensor (HA's built-in integration, added
via Settings -> Devices & Services -- not YAML, as of current HA versions)
watches each car's own DHCP-reserved IP (found via its Wi-Fi Diagnostics
screen, then confirmed by MAC-vendor lookup against "Tesla, Inc." -- not
guessed from ARP-table circumstantial evidence, which produced a
false-positive candidate with a randomized MAC address before the real one
was found this way). An automation
(`automations.yaml`'s `tesla_carport_arrival_refresh`) fires when either
sensor flips on, waits two minutes, then reloads the Tesla Fleet
integration to force a fresh poll while the car is still awake -- closing
the exact gap the cloud-only polling missed.

**A second, related fix: `get_current_gated_temperature()` now refuses to
return a reading older than `max_age` (default 1 hour).** While a car is
asleep, its last-known reading can't refresh at all (the whole point of
the arrival automation above is to catch it *before* sleep, not to wake it
routinely afterward, which would just trade this problem for real vehicle
battery drain). Once that last-known reading is old enough, presenting it
as "the current temperature" would be actively misleading -- real outdoor
temperature can change meaningfully within an hour -- so it's excluded
entirely rather than shown as if fresh, the same "no data is better than
wrong data" convention as everywhere else in this module.

**Billing-month tiering** approximates with calendar-month boundaries
(`BILLING_CYCLE_START_DAY`), stated explicitly in the report rather than
buried. RMP's real cycle runs roughly the 22nd to the 20th (the bill
summary for 07/22-08/20/2026 confirms it).

**A rate change inside a month** (Aug 10, 2026) splits the standard plan's
month into segments: each segment's metered kWh at its own version's rates,
with the 400 kWh first block prorated by the segment's share of the
month's days. TOU needs nothing special, since every hour looks up its own
rate. The split is the usual utility treatment but is not confirmed
against RMP's line items: the emailed bill notices carry only totals. On
the real August usage the alternatives -- all old rates, all new, or kWh
split by days -- land within $1.65 of each other for the month (and within
$4 of the old-rates-only figure the report used before the new version was
added), so the open question cannot move the plan comparison materially.

**Cron sequencing** doesn't chase RMP's variable daily-poll time -- the
report is self-describing, using each archive file's own `fetched_at`
rather than wall-clock `now()`, the same defensive pattern the Daily Energy
Story dashboard already uses for its `-2d` span offset. Runs every 2 hours
(not once daily) precisely so it doesn't need to guess when RMP's own
coordinator actually refreshes the archive on a given day -- whichever run
happens after that day's real update picks it up within a couple hours,
rather than waiting up to 24.

## File layout

```
energy_report/
  tariffs.py          # TARIFF_VERSIONS registry, tariff_for_date(), season_for(),
                       # is_on_peak(), holiday observance-shift logic
  billing.py           # compute_schedule1_cost(), compute_tou_cost(), both
                       # tariff-version-aware; calendar-month grouping
  archive_loader.py     # reads rocky_mountain_power_archive/*.json, gap-aware,
                       # hour-ending -> hour-start conversion
  ha_recorder.py         # read-only sqlite3 access: states/states_meta join,
                       # UTC epoch -> America/Denver, binary_sensor on/off
                       # intervals, numeric sensor samples
  disaggregation.py      # A/C kWh (on-time x 5.8kW), EV kWh (passed in,
                       # from cars_dashboard.charging), other = residual
  sensitivity.py          # the lever framework + two implemented levers +
                       # two pending levers; shift_ev_to_offpeak
  plan_comparison.py      # month-by-month standard vs. TOU vs. TOU with
                       # charging moved off-peak
  render.py                # HTML/Chart.js template, mirrors
                       # generate_local_bw_dashboard.py's conventions
  generate_report.py        # CLI entry point, ties it together, atomic write
  deploy.sh                  # rsync to domus; prints (doesn't run) the
                       # one-time cron/nginx/container steps below
  tests/                       # pytest, run via energy_report/.venv
```

Deployed as a proper Python package (relative imports throughout) rather
than a single self-contained script like the infrastructure project's
bandwidth dashboards -- this has genuine correctness requirements (holiday/
DST-observance shifting, tiered billing, hour-ending timestamp conversion,
gap handling) worth isolating and unit-testing per module. Still
stdlib-only in production; pytest is a dev-only dependency in a scoped
`energy_report/.venv/`.

## Setup

1. `energy_report/deploy.sh` -- rsyncs the package to
   `domus:/opt/home-intelligence/energy_report/` and prints the remaining
   manual steps (it does not run them, since they touch a live, shared
   container and this machine's crontab).
2. Add a cron entry on domus running
   `python3 -m energy_report.generate_report` (module invocation, not a
   direct script path -- required because of the relative imports above)
   with `cwd=/opt/home-intelligence`, pointing `--archive-dir` and
   `--db-path` at the live archive/recorder DB, `--output` at
   `energy_report/output/index.html`.
3. Add an `/energy-report/` `location` block to
   `/etc/nginx-ha-proxy/default.conf`, above the existing catch-all
   `location /`.
4. Recreate (stop/rm/re-run, not just restart) the `ha-proxy` container with
   one additional bind mount for the report's output directory -- Docker
   can't add a mount to a running container, and there's no compose file
   managing this bare `docker run`.
5. Add a `zone:` block to domus's `configuration.yaml` named "Carport"
   (lat/long at the carport's center, tight radius -- e.g. 15m, enough to
   exclude the driveway/street but loose enough for normal GPS jitter) for
   the south-side/carport temperature reading above. Confirm empirically
   (check each Tesla's `device_tracker` state while actually parked there)
   rather than trusting the radius blindly.
6. Find each Tesla's real Wi-Fi MAC address from its own touchscreen
   (Settings -> ... -> Wi-Fi -> Diagnostics), not guessed from ARP-table
   circumstantial evidence -- confirm via a MAC-vendor lookup against
   "Tesla, Inc." Add a DHCP static reservation for each on pfSense, then
   (via HA's UI, Settings -> Devices & Services -> Add Integration -- the
   `ping` integration is not YAML-configurable in current HA) add one
   `ping` binary_sensor per car pointed at its reserved IP. Add the
   `tesla_carport_arrival_refresh` automation to `automations.yaml`
   (triggers on either ping sensor turning on, waits 2 minutes, reloads the
   Tesla Fleet config entry) -- see the "real reliability gap" writeup
   above for why.

## Known risks / things to watch

- **A/C and EV charging are estimated, not separately metered.** A/C uses a
  nameplate-derived constant draw, not measured power -- real compressor
  draw varies with outdoor temperature and duty cycle. EV charging comes
  from the Cars page's hourly figures (`cars_dashboard.charging`): the
  Wall Connector's meter from 2026-12-11, each car's `charge_energy_added`
  counter ÷ 0.90 before that. Until v1.0.66 it integrated Fleet's
  `charger_power`, which overcounted whenever a car fell asleep right after
  charging (HA held the last charging power until the car woke: 14-16
  phantom hours at 7 kW on 2026-12-01 and 12-02). See
  `docs/cars-dashboard.md`.
- **EV charger sensors are mostly `unknown`/`unavailable` today**, with only
  occasional real readings -- the report explicitly shows "no on-peak
  charging observed yet" rather than a misleading `$0` savings for a lever
  it can't actually compute.
- **Every sensitivity lever is a best-case/upper-bound re-pricing of
  already-observed hours, not a simulation of new behavior** -- shifting EV
  charging doesn't confirm the car will actually be plugged in and idle
  during the hypothetical off-peak window.
- **Billing-cycle start day is assumed, not confirmed** -- calendar-month
  boundaries are a stated approximation, not RMP's actual billing cycle
  (roughly the 22nd to the 20th).
- **How RMP split the August 2026 bill across its Aug 10 rate change is
  assumed** -- see "A rate change inside a month" above; worth under $2.
- **Winter projections are deliberately withheld until winter data exists**
  -- there is currently no mechanism to validate a winter-rate projection
  built from summer usage patterns, and showing one anyway would be a
  confident-looking number built on an unverified assumption.
- **The south-side/carport temperature reading depends on a car actually
  being parked there**, which is intermittent by nature -- most days will
  show a real gap in that line, not a missing-data bug. Its daily averages
  aren't duration-weighted (see above), and the "Carport" zone's radius was
  set from a single estimate, not exhaustively field-tested against every
  parking scenario (driveway/street parking is rare per the household's own
  routine, but would read a few degrees warm if it ever slipped inside the
  zone boundary).
- **Even with the Wi-Fi arrival automation, a reading can still lag if
  neither the automation nor HA's normal ~10-minute poll happens to land
  before the vehicle sleeps again** -- the 1-hour staleness cutoff (see
  above) means the *current* reading just goes blank rather than showing
  something wrong in that case, but it's a real, expected gap, not
  something to be alarmed by.

## Status

- [x] `tariffs.py`
- [x] `billing.py`
- [x] `archive_loader.py`
- [x] `ha_recorder.py`
- [x] `disaggregation.py`
- [x] `sensitivity.py`
- [x] `render.py`
- [x] `generate_report.py`
- [x] Unit tests (92 passing) across all logic modules, including a
      tariff-version boundary lookup, holiday weekend-observance shifting
      (including a cross-year-boundary case), a DST transition date, the
      cross-hour-boundary EV step-hold bug found and fixed during
      development, independence between sensitivity levers, the
      south-side/carport temperature gating logic (zone-membership interval
      reconstruction, presence-gated averaging, and the anchor-at-window-start
      behavior needed for a car parked since before the report's window opens),
      and the 1-hour staleness cutoff on the current-reading function
- [x] `deploy.sh`
- [x] Tesla Wi-Fi arrival automation (`tesla_carport_arrival_refresh`) and
      the 1-hour staleness cutoff on `get_current_gated_temperature()` --
      closes a real reliability gap found after initial deployment (see the
      "real reliability gap" writeup above)
- [x] South-side/carport temperature series (`get_gated_temperature_samples()`
      in `ha_recorder.py`, wired into `generate_report.py`/`render.py`'s
      existing outdoor-temperature chart)
- [ ] Deployed to domus and verified end-to-end (cron entry live, nginx
      location block added, `ha-proxy` container recreated with the new
      bind mount, `curl` against the real URL confirmed)
- [x] Shared cross-page nav + light/dark/auto theming (`site_shared`
      package) -- this page went from light-only (no dark palette existed
      at all) to full light/dark/auto, Chart.js grid/tick colors now
      theme-aware and redraw on toggle via named chart instances
      (`disaggChart`/`peakChart`/`tempChart`, previously anonymous). Full
      writeup in `docs/site-shared.md`. `<meta http-equiv="refresh">` and
      the Chart.js-via-CDN approach were explicitly left unchanged --
      out of scope for this change.
- [x] RMP sync staleness banner (`RmpSyncHealth` in `render.py`,
      `_get_rmp_sync_health()` in `generate_report.py`) -- reads the
      `custom_components/rocky_mountain_power` integration's new
      ok/stale/stuck entities and shows a fix-instructions banner when the
      daily sync has gone stale/stuck, mirroring `cigar_dashboard`'s
      collector-health banner. Server-rendered only, no client-side
      redraw wiring -- this page's `<meta http-equiv="refresh">` reload
      already covers it. See `docs/rmp-integration.md`'s "Staleness
      alert" section.
- [x] Swipe-to-navigate between the three pages (`nav.render_swipe_nav_script`
      in `site_shared`). Full writeup in `docs/site-shared.md`. Confirmed
      live on a real iPad, both directions.
- [x] Manual light/dark/auto toggle removed entirely, from every page --
      the site always follows the OS now. Nav links are also now hidden
      on any touch-capable device (swipe replaces them there) -- confirmed
      via a real iPad simulator that `.site-nav` is fully hidden on this
      page. Full writeup in `docs/site-shared.md`.
- [x] Nav now links to a 4th page, `control_panel` (`/control/`) --
      no changes needed here beyond `site_shared.nav.PAGES` gaining an
      entry. See `docs/control-panel.md`.

## Phase 2 (deferred): AI narrative layer

Once Phase 1 ships and the numbers are trusted, an optional layer calls the
self-hosted Ardua AI platform (`~/Developer/ardua-ai`) to narrate the
already-computed numbers -- a new `energy-advisor` Advisor, registered as
its own app with its own API key. Per that project's own governing
principle (`docs/ardua-ai-integration/ai-001-daily-ai-insight-card.md`):
**the AI explains, it does not calculate.** The report generator would build
a compact structured JSON summary (totals, cost comparison, disaggregation
breakdown) and POST it to `/v1/advisor/energy-advisor/chat`, embedding the
returned narrative at the top of the HTML report. Registering a new app
means editing the ansible vault and redeploying the shared ai-api stack --
that redeploy needs explicit confirmation immediately before running it,
not just because the vault password file happens to be available locally.
