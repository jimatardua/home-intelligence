# Cars dashboard

`cars_dashboard/` generates the **Cars** page, `https://domus.ardua.com/cars/`:
both Teslas now, what home charging costs, the Wall Connector, and slower
trends (battery health, drain while parked, efficiency against temperature).

It is the sixth page in the `site_shared` family (Home, Cigars, Energy,
Utilities, **Cars**, Control), and part of the kitchen iPad's swipe order. Like
the others it's a static page generated on domus every 5 minutes by cron from
HA's recorder database (read-only), served by the `ha-proxy` nginx container,
with `data.json` refetched every 60 s. See `docs/site-shared.md` for the
shared nav, theme and favicon.

## Sources

| What | Where it comes from |
|---|---|
| Battery, range, charge limit, charging state, location, locks/doors/windows, asleep/awake | Tesla Fleet (`sensor.jim_s_tesla_*`, `sensor.irina_s_tesla_*`, ...), last *real* state of each |
| Miles | Tesla Fleet odometers, recorded since **2026-12-11** (enabled for tire rotation) |
| Tire rotation | `tire_rotation` (log `/opt/home-intelligence/data/tire_rotations.json`), see `docs/tire-rotation.md` |
| Energy into each battery | each car's `charge_energy_added` counter |
| Energy from the wall | Tesla Wall Connector integration (`sensor.tesla_wall_connector_energy`), metered since **2026-12-11** |
| House usage, for cost | `rocky_mountain_power:energy_consumption` (as on the Utilities page) |

Every Fleet value is the last non-gap state (`get_last_known_state` /
`get_last_numeric_reading`): Fleet only reports while a car is awake, HA
writes rows only on change, and every integration reload writes `unknown` for
everything. A sleeping car in the carport keeps its last values, which are
still true.

**The frunk and trunk need one more check.** After a reload, while a car is
asleep and Fleet has nothing from it yet, the lock, doors and windows go
`unknown`, but the frunk and trunk covers go `open`: the integration reports
"not closed" when it has no value. On 2026-12-11 and 12-12 that showed both
cars' frunk and trunk open several times while they were shut and locked.
Every such phantom `open` arrives in the same reload burst as the car's lock
going `unknown` (within a second or two, in no fixed order). So an `open`
only counts if the lock had a real state as of two seconds after it
(`fleet.last_real_hatch_state`, `RELOAD_BURST`); otherwise the page falls
back to the cover's last trusted state. A `closed` always counts. If a cover
has no trusted state at all, it's listed as not reporting rather than open.

## The Wall Connector

Gen 3, `10.0.128.108` on `ComancheIOT` (DHCP reservation, set 2026-12-11),
firmware 26.42.0, behind the pool house panel. Added to HA as the core
**Tesla Wall Connector** integration on 2026-12-11 (local polling, no auth, no
cloud). Both cars charge only from it (Jim: the mobile connectors haven't been
used in years), so its lifetime counter is all of the cars' home charging:
5,982 kWh across 760 sessions when added.

- It does **not** know which car is plugged in. Each hour's metered energy is
  split between the cars by how much each battery gained that hour; energy no
  battery claimed is shown as "unattributed".
- **Don't use `sensor.tesla_wall_connector_total_power`.** It sums three
  phases, and on this split-phase circuit the third is spurious: it read
  9.3 kW while the car drew 7.3 kW (31.6 A × 231 V). The energy counters
  (`energy`, `session_energy`) are the Wall Connector's own and agree with the
  car: 1.11 kWh in 10 minutes, and 12.3 kWh in a 1 h 41 min session.
- HA doesn't expose the session count or charging time from the local API's
  `/api/1/lifetime`; the page doesn't show them.

## Charging energy and cost

**Per hour, per car** (`charging.attribute_hours`):

- **Metered hours** (from 2026-12-11): the Wall Connector's kWh for the hour,
  split by each battery's gain that hour.
- **Earlier hours**: each battery's gain ÷ `ASSUMED_CHARGING_EFFICIENCY`
  (0.90). The first metered session measured 93%.

**Why the batteries' counters and not Fleet's charger power.** Integrating
`charger_power` (as the energy report and home dashboard once did) overcounts
badly. A car often
falls asleep minutes after a charge finishes, before it reports 0 kW, and HA
then holds the charging power until the car next wakes. On 2026-12-01 and
12-02 that invented 14–16 hours of 7 kW each night, about 240 kWh too much for
Irina's car in December. Ending the power at the moment the car fell asleep
cut real charging instead, because Fleet sometimes marks a car asleep while it
is still charging. `charge_energy_added` is a running total, so a missed
reading only delays an increase and never invents one. Its rises are spread
evenly between readings at Fleet's regular ~10-minute polling. After a longer
silence they're placed where the charging must have happened, no wider than
11.5 kW allows: right after the earlier reading if the session continued,
right before the later one if a new session began.

**Cost** (`charging.marginal_charging_cost`) is what the charging added to the
month's bill on the plan Jim is actually on, RMP's standard tiered Schedule 1
(**not TOU**; the energy report shows TOU would have saved $10 over 153 days).
It is the energy charge for the house's month minus the same charge without
the cars, so the cars' kWh are priced in whichever tiers they pushed the bill
into, using `energy_report.billing`. The house's month is RMP's posted hours
plus the charging in hours RMP hasn't posted yet (it lags 1–2 days). It
excludes the customer charge (unchanged by the cars), and taxes and fees (a
backlog item for the Utilities page too). Each car's share is proportional to
its kWh.

**Cost per mile** is hidden until a car has driven 100+ miles in the month.
It divides the charging cost *of the span the miles cover* by those miles:
in a month where odometer history starts partway through (December 2026),
the Cost column is still the whole month's charging, but cost per mile uses
only the charging in hours that end after the first odometer reading.
**Charging efficiency** (battery ÷ wall) only shows once at least 80% of a car's
energy that month was metered: before that, the wall side is the 90%
assumption, so the ratio would only repeat it.

The energy report's EV share of each hour and the home dashboard's
"A/C + EV usage today" use these same hourly figures, through
`charging.charging_kwh_by_hour` (per car, plus `unattributed` for metered
energy no battery claimed; keyed by epoch seconds so the repeated 1 a.m. hour
when DST ends stays two hours).

## Gas-car comparison

Under each month, once a car has driven 100+ miles: what the same miles
would have cost in a gas car, the charging for the same span (as for cost
per mile), and the difference. `cars_dashboard/gas.py` holds the inputs.

Each Tesla is set against a current equivalent of the gas car it replaced
(Jim, 2026-12-11: like-for-like rather than the old cars themselves):

| Tesla | Replaced | Compared with | EPA combined | Fuel |
|---|---|---|---|---|
| Jim's | 2013 BMW 528i | 2025 BMW 530i xDrive | 30 mpg (27 city / 35 hwy) | premium |
| Irina's | 2018 RAV4 AWD (gas) | 2023 Toyota RAV4 AWD | 29 mpg (27 / 33, XLE AWD) | regular |

- The 530i's drivetrain is assumed (RWD is 31 mpg). 2023 RAV4 AWD trims
  run 28–30 combined; 29 is EPA's 55/45 harmonic weighting of the XLE AWD's
  city and highway ratings.
- fueleconomy.gov refused connections from homer, so the ratings come from
  listings that quote EPA (Kelley Blue Book, CarMax, CarGurus, California's
  DriveClean). Worth a spot-check there.
- Pump prices are AAA's Salt Lake City metro average, hand-maintained in
  `GAS_PRICES` with an as-of date, like the utility tariffs (backlog item to
  refresh). A month uses the newest price on or before its last day, so a
  finished month keeps the price that applied then; a month older than the
  first price uses the first one.
- Electric is home charging only. Charging away from home would make it
  look cheaper than it was; there has been none since the page started.
- Charging in a month isn't exactly the energy for that month's miles (a
  car can charge on the 31st for driving on the 1st). Over a month the
  mismatch is small; it's why the comparison waits for 100 miles.

## Trends

- **Battery health: estimated range at 100%.** Each rated-range reading ÷
  the charge level from the same poll × 100, using only readings at 40%+ (the
  level is a whole percent, so at low charge its rounding alone moves the
  estimate several miles). It's the daily median, since July 13. The headline
  is the median of the last 7 days; the note compares it with the first 7. A
  trend over months, not a capacity test. First values: Jim's 323 → 314 mi,
  Irina's 299 → 293 mi.
- **Drain while parked at home.** Battery % barely moves overnight and is a
  whole number (an early version read 0% almost every night), so this uses
  rated range, reported to 0.01 mi. A stretch runs from the last reading
  before 10 PM to the car's first *changed* reading after 7 AM: an
  integration reload restates the unchanged value, which says nothing; a car
  that wakes reports afresh. It qualifies only if:
  - the car was in the Carport at both ends,
  - it wasn't charging and its battery gained nothing,
  - the odometer didn't move (once odometer history exists),
  - the range didn't rise,
  - and it lasted at least 6 hours.

  The loss is scaled to miles per day. A car left for days gives one long
  stretch, counted once. The headline is the median over the last 30 nights.
  First values: about 0.9 mi/day for Jim's car and 2.4 for Irina's.
- **Driving efficiency vs. outside temperature.** One dot per car per full
  Monday–Sunday week with 100+ miles: miles ÷ wall kWh that week (so it
  includes charging losses and won't match the car's own Wh/mi), against the
  mean of the car's outside-temperature readings. Weekly, not per trip:
  charging lags driving, so single weeks are noisy. Starts after the first
  full week of odometer history (the week of Dec 14).

## Colors

The two cars are categorical slots 1 and 3 (blue, aqua), checked with the
dataviz palette validator against both card surfaces, all pairs. They aren't
the cars' paint, because red is the pages' warning color. Aqua is under 3:1
contrast on the light card, so every chart carries a legend or direct labels
and the numbers are also in text.

## Deploy

`cars_dashboard/deploy.sh` syncs the package and prints the one-time steps:
- a first run by hand,
- the cron entry,
- the nginx `location /cars/`,
- recreating `ha-proxy` with the new output mount.

Deploy `site_shared`, `energy_report`, `tire_rotation` and
`utilities_dashboard` first: this page imports all four. Adding `cars` to
`site_shared.nav.PAGES` puts the link on every page, so deploy the page
before (or with) `site_shared`.

## Low charge-limit warning

A car's card shows a red "Charge limit N%, below the usual 80%" line while
its limit is under `LOW_CHARGE_LIMIT_PCT` (70) in `render.py`. It uses the
last real Fleet reading, so it survives dropouts. The matching phone
notification and the "car not charging" alert are HA automations: see
[ev-charging-alerts.md](ev-charging-alerts.md).

## Known limits

- Odometer history begins 2026-12-11. Miles, cost per mile and efficiency
  against temperature fill in over the following weeks.
- Charging before 2026-12-11 is an estimate (battery counter ÷ 0.90).
- Which car the Wall Connector is feeding is inferred from Fleet's charging
  state; with both cars charging, or neither reporting, the page says "a car".
- Fleet can lag: a car that just woke may show a stale battery level for up
  to ~10 minutes.
