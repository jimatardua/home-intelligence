# Roadmap

## Phase 1

Infrastructure

- ~~Install Ubuntu LTS VM~~ — deployed as HA Supervised bare metal on a
  Raspberry Pi 4 (domus) running Debian 12 instead; see hardware.md
- Install Home Assistant — done, onboarding complete
- Configure backups — done: daily encrypted backups on domus
  (`/var/lib/homeassistant/backup`, retaining 7), copied off-box nightly by
  lenny's rsnapshot (04:01, as `popcorn`). The NFS mount to nas44t that
  this line used to describe no longer exists (`ha mounts info`, checked
  2026-12-11); see docs/ha-core-upgrade-plan.md
- ~~Configure HTTPS~~ — deferred by design. HA stays HTTP on the internal
  LAN; if this is ever exposed externally, TLS terminates at the sideshowbob
  nginx reverse proxy, not on HA itself. If/when that proxy is added,
  configure HA's `http:` integration (`use_x_forwarded_for`,
  `trusted_proxies`) to trust it. Residual risk is LAN-local sniffing of
  credentials/session cookies, which is a network segmentation question
  (keep untrusted/IoT devices off the trusted LAN segment), not something
  HTTPS-on-HA would meaningfully fix here.
- Configure DNS — done: domus.ardua.lan resolves to 192.168.128.20

## Phase 2

Core integrations

- ~~Nest~~ / ~~Google Calendar~~ — done: both use one Google Cloud OAuth
  project/consent screen (`home-intelligence`), reusing the same Client
  ID/Secret. Real gotcha along the way: when the OAuth client was first
  created, the Client ID got misread off the screen and was one character
  short (`fik0nna2ik6` instead of the actual `fik0nnna2ik6`) — every
  "invalid_client" failure across ~40 minutes of retries was that typo, not
  Google's propagation delay it initially looked like. Fixed by re-reading
  the ID directly from the Google Cloud console and correcting it in both
  HA's stored application credentials and the Nest Device Access project.
  Lesson: when a newly-created ID/secret is read off a screen once and
  reused everywhere, re-verify it against the source before blaming
  external delay for a persistent auth failure.

  Nest device linking (separate from the above) needed its own detour:
  HA's Nest setup asks for two different project IDs that must NOT match
  (validated in `nest/config_flow.py`) — the actual Google Cloud project ID
  (`home-intelligence-502314`, used for Pub/Sub topic/subscription paths)
  and the Nest Device Access Console project ID (`732d4676-...`, used in
  the actual OAuth authorization URL). Mixing them up produces Google's
  generic "Something went wrong" error on the Nest authorization screen —
  confirmed against Google's own PCM error docs and HA's source, since
  the field labels alone don't disambiguate which ID goes where. Also:
  the Cloud Pub/Sub API must be manually enabled on the GCP project (easy
  to skip since Nest/HA doesn't use realtime events for anything we
  wanted — camera/doorbell — but the SDM integration requires a Pub/Sub
  topic + subscription regardless), and the Device Access project's
  Pub/Sub topic field must be enabled and pointed at the topic HA creates
  mid-flow before the config flow can finish.
- ~~Tesla (Jim)~~ / ~~Tesla (Irina)~~ — done: both vehicles turned out to be
  on one Tesla account, so a single Tesla Fleet integration covers both
  (Jim's Tesla + Irina's Tesla, both Model Y). Read-only scopes only
  (`vehicle_device_data`, `vehicle_location`), matching "observe only."
  Setup required: a Tesla Developer app (Fleet API, usage-based billing
  with a $10/mo personal-use credit), a public domain hosting a
  Tesla-generated EC public key at
  `https://www.ardua.com/.well-known/appspecific/com.tesla.3p.public-key.pem`
  (private key lives in HA's own config dir, `tesla_fleet.key`, covered by
  existing backups — Tesla never holds it), and the `my.home-assistant.io`
  redirect helper for OAuth. Command scopes intentionally deferred to
  Phase 4+ when automations are actually wanted.
- ~~Weather~~ — done: Met.no integration added. Caught along the way: HA
  onboarding's address entry didn't actually persist — core.config was
  still sitting at HA's Amsterdam default (lat/long) with elevation 0.
  Fixed via the location map (drag the home marker, not just click) and
  manually entering elevation in meters (UI wouldn't accept feet despite
  US customary units). Worth checking core.config on any fresh HA install
  before trusting anything location-based.

Goal:

Observe.

Do not automate yet.

---

## Phase 3

Energy

- ~~Rocky Mountain Power usage~~ — done: no first-party HA integration
  exists (verified live: not in HA's Opower-supported utility list), and
  the only community option (`jaredhobbs/rocky-mountain-power`) requires
  disabling account MFA and is a fragile Selenium scraper — rejected for
  both reasons. Instead, built a custom `custom_components/rocky_mountain_power/`
  integration that talks to RMP's backend directly over HTTP, reverse
  engineered from their own Angular SPA's JS bundles: an Azure AD B2C login
  flow, plus (unexpectedly) a full client-side request-encryption layer
  (RSA-4096 handshake + AES-GCM + request signing) that has nothing to do
  with the session cookie. Full writeup, architecture, and known risks are
  in `docs/rmp-integration.md`. Notable gotcha: HA's native `aiohttp` got
  silently rejected by RMP's WAF (bare HTTP 400, no detail) at the exact
  login step where `requests` succeeded reliably, byte-identical request
  confirmed via a neutral echo endpoint — pointed at TLS fingerprinting,
  not a logic bug, so the client is deliberately synchronous (`requests`,
  dispatched via `hass.async_add_executor_job`) rather than native asyncio.
  Verified end-to-end: real hourly statistics land in
  `rocky_mountain_power:energy_consumption`, selectable as an Energy
  Dashboard "Grid consumption" source, with a parallel raw-JSON archive on
  disk per architecture.md's "don't discard historical data" principle.
- Gas usage -- live: Enbridge Gas Utah has no API and only monthly
  reads, so `gas_collector/` reads the meter's own Itron ERT radio
  broadcasts with an RTL-SDR dongle on mrteeny (rtlamr) and publishes the
  total in CCF to HA over MQTT. Built 2026-12-10, calibrated against the
  Enbridge bill and live 2026-12-11. See
  `docs/gas-meter.md`.
- Utilities dashboard -- built 2026-12-11: `/utilities/` shows
  electricity, water & sewer, and gas side by side (now, month to date
  with cost estimates, 30-day daily bars), from HA's long-term statistics.
  See `docs/utilities-dashboard.md`.
- Cars dashboard -- built 2026-12-11: `/cars/` shows both Teslas (battery,
  charging, locks, tire rotation), home charging and its cost per car per
  month, the Wall Connector (added to HA the same day), and trends for
  battery health, drain while parked and efficiency vs. temperature.
  See `docs/cars-dashboard.md`.
- Emporia Vue
- Physical outdoor weather sensor (e.g. Eve Weather, Matter-over-Thread) --
  the TOU report's outdoor-temperature chart currently reads
  `weather.forecast_home` (HA's built-in Met.no integration), which is a
  pure forecast-model value, not a real observation -- confirmed via its
  config entry (domain `met`) and Met.no's own API design (no ground
  station feed). A dedicated outdoor sensor would be a genuine measurement
  at the house itself, rather than a model estimate or NWS's nearest-
  station reading. Blocked on Thread border router placement -- domus
  currently has none (an HA integration entry that looked like a candidate
  turned out to just be Companion-protocol control of a Mac, not real
  Thread hardware) -- planned to be resolved once domus is relocated to
  the family room (see hardware.md).
- ~~Energy Dashboard~~ (partial, ahead of schedule) — built an "Energy &
  Comfort" HA dashboard using the two biggest known consumers we can
  already observe without Emporia Vue: HVAC and Tesla charging. Required
  two prerequisites worth remembering for any future dashboard work:
  (1) HA's default recorder purges raw history after only 10 days —
  changed to `purge_keep_days: 365` in configuration.yaml, since the
  default would have silently discarded exactly the granular data this
  dashboard needs. Long-term hourly statistics are unaffected either way
  (kept forever by default). (2) Installed HACS + the `apexcharts-card`
  community card for proper dual-line overlays (built-in History Graph
  can't do this well). Also added a small reusable template sensor,
  `binary_sensor.family_room_ac_running`, derived from the Nest
  thermostat's `hvac_action` attribute — this is the real "compressor is
  actively on" signal, distinct from just the thermostat's mode (cool/
  heat/off), which doesn't tell you whether it's actually running at any
  given moment. Dashboard has three cards: indoor vs outdoor temperature,
  AC-running vs vehicle-charging-status timeline, and vehicle charging
  power. Needs a couple of weeks of normal use (ideally spanning some hot
  afternoons) before the correlation view shows anything meaningful, since
  the underlying entities are brand new.
- ~~Daily Energy Story~~ — a second view on the "Energy & Comfort"
  dashboard: one apexcharts-card overlaying all six signals (whole-house
  power from RMP, indoor/outdoor temp, AC running, both cars' charging
  power) on a single shared time axis, so "was the spike from charging or
  HVAC" is a direct visual read instead of cross-referencing two separate
  cards. Both views converted from `masonry` to `panel` type so the charts
  use the full window width instead of a cramped multi-column layout.
  Hit a real, non-obvious HA recorder bug along the way: a statistic
  whose metadata has `has_sum=False` silently gets its `state` column
  dropped from every query, regardless of what's actually asked for or
  what's genuinely in the database — full story in
  `docs/rmp-integration.md`'s "Known risks" section. Chart currently
  defaults to two days back (`span: offset: -2d`) rather than "today" or
  "yesterday", since RMP's own reporting lag isn't fixed at exactly one
  day; expect to need to nudge that offset occasionally.

Goal:

Understand electrical consumption.

---

## Phase 4

Automations

- Window notifications
- HVAC recommendations
- ~~EV charging reminders~~ — built 2026-12-20 as two alerts: a plugged-in
  car that isn't charging, and a charge limit set low (also on the Cars
  page). Plug-in and on-peak reminders deliberately left out. See
  `docs/ev-charging-alerts.md`.
- Shade scheduling

Goal:

Improve comfort while reducing cost.

---

## Phase 5

AI

Connect Ardua AI.

Capabilities:

- Daily home reports

- TOU optimization

- HVAC recommendations

- Explain unusual energy consumption

- Detect anomalies

- Long-term trend analysis

---

## Phase 6

Predictive optimization

Future possibilities

- Weather-aware HVAC scheduling

- Occupancy-aware automation

- Electricity cost optimization

- Vacation mode

- Predictive maintenance

- Natural-language interaction

---

## Backlog

Not scheduled; picked up when convenient.

- **Move the last two Tuya devices off the internal network.** The
  front-door camera's reboot smart plug and the back-patio light switch are
  both in the Smart Life app (another Tuya-family app) on the internal
  `Comanche` network. They were set up before `ComancheIOT` existed. One of
  them is the Espressif device at 192.168.128.245 noted in hardware.md.
  Neither offers a Wi-Fi change in Smart Life's device settings (likely
  older firmware), so each needs a reset and re-pair:
  - Re-pair back into **Smart Life**, not the Tuya app, on `ComancheIOT`,
    keeping the **same device names**. Alexa controls the patio switch
    through the Smart Life skill (cloud-to-cloud, so the network doesn't
    matter to Alexa). A re-pair usually gives the device a new ID, so
    afterwards run Alexa discovery, delete the old offline entry, and
    re-point any routines or groups.
  - Camera plug: after a reset it usually stays off until paired, so plug
    the camera straight into the wall meanwhile, or accept a few minutes of
    camera downtime.
  - Reserve each device's IP in the GFiber app, then add it to HA through
    tuya-local with "cloud-assisted device setup with fresh login" and the
    Smart Life User Code (HA's saved login is the Tuya account). Record
    each device in hardware.md.
  - Don't block these two from the internet. Alexa depends on Tuya's cloud.
- ~~Optional: block the rear spotlights' internet access~~ — **not
  achievable (2026-12-20):** the spotlights are behind the GFiber router,
  not the pfSense firewall, and the GFiber router doesn't offer per-device
  outbound firewall rules.
- **Optional: route Alexa through HA** instead of brand skills, so app and
  network choices stop mattering to Alexa. Check what
  `alexa_smart_home_bridge/` already covers first.
- **Done (2026-12-13): HA core upgraded to 2026.12.2**, then tuya-local
  2026.11.2, Mosquitto 7.1.3 and Matter Server 9.3.0. The record is in
  docs/ha-core-upgrade-plan.md.
