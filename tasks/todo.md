# Plan: Cars page (both Teslas)

Status: **approved by Jim 2026-12-11.** Branch `feat/cars-page`.
(The tire-rotation plan and its review are in git history: `git show v1.0.62:tasks/todo.md`.)

## Goal

A sixth page in the dashboard family, `https://domus.ardua.com/cars/` (nav label "Cars"), for both Model Ys: how each car is right now, how far it's driven, what home charging costs, and slower trends (efficiency in the cold, overnight drain, battery health).

Jim picked metrics #2–#8 from the first list. Dropped: #9 (garage/trip stats: both cars sleep in the carport every night) and TOU-based charging cost (see below).

## Facts checked live (2026-12-11)

- **Rate plan: standard Schedule 1 (tiered), not TOU.** The TOU report agrees with Jim: over 153 days TOU would have saved $10.19 in total (and costs $2.63 *more* so far in December); the annual projection is a wash. On the standard plan, *when* a car charges doesn't change the price, so the cars' scheduled-charging windows are harmless but irrelevant. Charging cost is priced at standard rates.
- **Wall Connector:** Gen 3, `10.0.128.108` on `ComancheIOT`, firmware 26.42.0, reachable from domus. Local API (`/api/1/vitals`, `/lifetime`, `/wifi_status`), no auth. Lifetime: **5,975 kWh**, 760 sessions, ~756 h charging. Live: voltage, current, session kWh, temperatures. **Not in HA yet** (no `tesla_wall_connector` entry). It does **not** say which car is plugged in.
- **Tesla Fleet history since 2026-07-13**, both cars: `charger_power`, `charge_energy_added` (resets each session), `battery_level`, `battery_range`, `outside_temperature`, `charging`, `charge_cable`, location, locks/doors/windows. Recorder keeps 365 days.
- **Odometers only since 2026-12-11** (enabled today), so anything per-mile starts now.
- Jim's Tesla 7,320 mi (2026 red), Irina's Tesla ~33,204 mi (2023 gray). Both charge only at home, only on this one Wall Connector (Jim; the mobile connectors haven't been used), so its total is all of the cars' charging.
- Each new page needs an nginx `location` and a new bind mount on `ha-proxy`, which means recreating the container (as for every page so far).

## Page design

Same family as the others: Python on domus, cron every 5 min, reads HA's recorder read-only, writes `index.html` + `data.json`, page refetches `data.json`, hand-rolled SVG charts, shared nav/theme from `site_shared`. Two car cards side by side (stacked on a phone), then a charging section, then trends.

**Car card** (one per car), now:
- Battery % (bar) and range; charge limit; charging state (if charging: kW and kWh this session).
- Where it is (Carport / away) and "all closed": locked, windows, doors, frunk, trunk, charge port. One line, red only when something's open or unlocked.
- Tire rotation: miles to go (from `tire_rotation`, always shown here).
- How fresh the data is (Fleet only updates while the car is awake).

**This month**, per car and combined (calendar month, last month alongside for comparison):
- Miles driven (odometer; from 2026-12-11).
- Home charging: kWh and **cost at standard rates**.
- Cost per mile, once there are miles to divide by.

**Charging** (Wall Connector):
- Live session: which car (from Fleet's charging state), kW, kWh so far, duration.
- Lifetime kWh and sessions.
- Charging efficiency per car: energy into the battery ÷ energy from the wall, monthly.

**Trends** (from July unless noted):
- Daily home-charging kWh per car, 30 days (stacked bars).
- Efficiency, mi/kWh per week vs. average outside temperature, from today.
- Overnight drain: % lost per night while parked and not charging, weekly median per car.
- Battery health: estimated full-charge range = range ÷ battery %, daily median per car, since July.

## How each metric is computed (and its limits)

| Metric | Source | Honest limits |
|---|---|---|
| Miles | odometer deltas | starts 2026-12-11; a car asleep all day = 0, correctly |
| Home kWh per car | integrate each car's `charger_power` (same as `energy_report`'s EV numbers), July onward | an estimate from ~10-min Fleet samples; cross-checked against the Wall Connector once it's in HA |
| Charging cost | what the cars added to each month's bill: Schedule 1 cost(house) − cost(house − EV kWh), via `energy_report.billing` | before taxes/fees (same as the Utilities page; RMP taxes are a backlog item); tier boundaries by calendar month |
| Cost per mile | cost ÷ miles | needs a few weeks of miles before it means much |
| Charging efficiency | `charge_energy_added` (battery side) ÷ wall kWh | wall side is an estimate until the Wall Connector is in HA |
| Efficiency vs temperature | miles ÷ wall kWh per week, vs car's outside temp | weekly, not per trip (no trip data while asleep); includes charging losses, so it won't match the car's own Wh/mi |
| Overnight drain | battery % drop between last reading before and first after an overnight period with no charging | readings only while awake; nights with charging are skipped |
| Battery health | `battery_range` ÷ `battery_level` × 100 | rated range, not a capacity test; noisy day to day, meaningful over months |

## Wall Connector: how to bring it in

**Recommended: HA's built-in Tesla Wall Connector integration** (local polling, no cloud, no new code). It adds lifetime energy (`total_increasing`, so HA keeps long-term statistics), power, session energy, voltage, current, temperatures and connected/contactor state. The page reads it from the recorder like everything else.
- Needs: adding the integration in HA (Settings → Devices & services → Add → Tesla Wall Connector → `10.0.128.108`); I can do it via HA's API with Jim's OK, or Jim clicks through it.
- **Jim:** a DHCP reservation for `10.0.128.108` in the GFiber app, so the address can't change.
- History only from when it's added; July–now stays on the Fleet estimate (labelled), and the first months overlap so the two can be compared.

## Code

- `cars_dashboard/` (new, mirrors `utilities_dashboard/`): `summary.py` (all metrics, pure functions over recorder reads), `render.py`, `generate_dashboard.py`, `deploy.sh`, `tests/` against a fixture recorder.
- Reuses `energy_report.ha_recorder` / `billing` / `tariffs` / `disaggregation`, `tire_rotation`, `site_shared` (nav, theme, output, values). `site_shared.nav.PAGES` gains `"cars"` (also joins the kiosk's swipe order).
- Docs: `docs/cars-dashboard.md`, `docs/site-shared.md` (PAGES), `hardware.md` (Wall Connector IP), CHANGELOG/VERSION at merge.

## Steps

- [x] Questions below answered
- [x] Wall Connector into HA (Jim: DHCP reservation; integration added); confirm its sensors record
- [x] `cars_dashboard/summary.py` + tests: status card, monthly miles/kWh/cost, charging efficiency
- [x] Trends + tests: daily kWh, efficiency vs temp, drain, battery health
- [x] `render.py` / `generate_dashboard.py`; nav entry
- [x] Trial run on domus in a temp dir against the real recorder
- [x] Deploy: package, cron, nginx `location /cars/`, `ha-proxy` recreate with the new mount (each with Jim's go-ahead; recreate = brief HA proxy blip)
- [x] Verify live (phone + iPad sizes); docs
- [ ] Commit and PR (waiting for Jim)

## Failure modes and safeguards

| Risk | Safeguard |
|---|---|
| Fleet blanks every sensor after a reload (Wi-Fi-arrival automation) | read last *numeric* values, as tire_rotation does; freshness shown per car |
| A car asleep for days looks "stale" | staleness shown as information ("as of 9:40"), not an error: asleep and parked is normal |
| Charger-power integration over/under-counts | cross-check monthly totals against the Wall Connector's lifetime counter once it's in HA; show both while they overlap |
| Cost looks precise but isn't the bill | label "estimated, before taxes & fees"; computed as the bill's increase from the EV kWh, not a flat rate |
| Wall Connector IP changes | DHCP reservation; integration shows unavailable rather than wrong numbers |
| Per-mile numbers off in week one (tiny denominators) | hide cost/mile and mi/kWh until a car has ≥ 100 mi in the period |
| ha-proxy recreate drops HA's web UI briefly | done deliberately, copying the current binds from `docker inspect` first |

## Answers (Jim, 2026-12-11)

1. Both cars charge only from this Wall Connector; the mobile connectors haven't been used (no road trips).
2. Add the Wall Connector to HA (Claude, via HA's API). Jim set the DHCP reservation for `10.0.128.108`.
3. Cars joins the kitchen iPad's swipe order.

## Review (2026-12-11)

Built on `feat/cars-page`; deployed to domus 2026-12-11 16:17; not committed yet. 81 new tests; every affected suite passes (energy_report 155, tire_rotation 47, utilities 45, home 87, control_panel 55, cigars 53, site_shared 61).

Changed from the plan, on evidence:
- **Charging energy from the batteries' `charge_energy_added` counters, not integrated `charger_power`.** The plan's source invented 14-16 h of 7 kW on Dec 1 and 2 (a car falls asleep after charging before reporting 0 kW; HA holds the value). Ending power at sleep undercut real charges (Fleet marks a car asleep mid-charge sometimes). Counters can't invent energy. Pre-meter wall kWh = battery / 0.90; the first metered session measured 93%. The energy report has the same overcount: backlog item.
- **Overnight drain in miles of range per parked day, not battery %.** % is a whole number and read 0 almost every night; range is to 0.01 mi. Stretches end at the next *changed* reading (reload restatements skipped).
- **Wall Connector `total_power` not used**: it adds a spurious third phase (9.3 kW shown vs 7.3 kW real). Energy counters verified against the car.
- **No session count / charging time**: HA's integration doesn't expose `/api/1/lifetime`'s counters.
- **Car colors** blue/aqua (validated palette), not the paint: red is the warning color.

First real numbers: November 305 kWh, $32.43 (about 10.6 c/kWh, upper tier); December so far 128 kWh, $10.53. Range at 100%: Jim's 323 -> 314 mi, Irina's 299 -> 293 since July. Drain parked: 0.9 and 2.4 mi/day.

Deploy (with Jim's go-ahead): synced energy_report, cars_dashboard, site_shared (checksums match the branch); first run by hand; nginx `location /cars/` (backup `default.conf.bak-20261211-cars`), config tested in a throwaway container, then ha-proxy recreated with its 7 binds + the Cars output (all pages and HA answered 200 after); cron every 5 min (backup `/tmp/crontab.bak-20261211-cars`), first run 16:20 OK; control page shell regenerated for the new nav. Energy report gets the Cars link at its next 2-hourly run. Verified live: phone (375 px, dark, no horizontal overflow, all four charts drawn) and iPad (1024 px, light).

Left: commit and PR. The trial copy `/tmp/hi-cars.qDUE` on domus is harmless and clears on reboot.

# Gas-car comparison on the Cars page (2026-12-11)

Jim asked for the gas comparison that was proposed with metric #2 ("optionally next to a gas-car equivalent") and then left out of the written plan.

Decisions (Jim): compare like-for-like with current equivalents of the cars they replaced, not the old cars themselves.
- Irina's Tesla vs a 2023 Toyota RAV4 AWD (gas): EPA 27 city / 33 hwy (XLE AWD; AWD trims range 28-30 combined) -> 29 mpg combined (EPA's 55/45 harmonic weighting), regular.
- Jim's Tesla vs a 2025 BMW 530i xDrive (successor of his 2013 528i): EPA 27/35/30, premium. xDrive assumed; RWD is 31.
- fueleconomy.gov refuses connections from here; figures are from third-party listings of the EPA ratings (KBB, CarMax, CarGurus, DriveClean). Jim to spot-check.
- Pump price: AAA Salt Lake City metro average, hand-maintained with an as-of date like the utility tariffs (Dec 11 2026: regular $3.1939, premium $3.7529).

Bug found on the way: a month's charging cost covers the whole month, but miles only start when odometer recording began (Dec 11), so December's cost per mile would have mixed 31 days of cost with 20 days of miles. Fix: miles_between returns the first odometer reading's time; each car's period also carries the kWh and cost of the charging since then, and cost per mile and the gas comparison use those.

- [x] `cars_dashboard/gas.py`: GasCar, dated pump prices, price lookup, gas cost; tests
- [x] FleetCar gets its gas twin; CarPeriod gets driven_kwh / driven_cost; miles_from becomes a datetime; tests
- [x] render: per-month "same miles in a gas car" table (only when a car has 100+ mi), notes; tests
- [x] Docs (cars-dashboard.md), backlog item to refresh pump prices, VERSION/CHANGELOG
- [x] Deploy cars_dashboard, verify live (phone dark, iPad)

Review: 99 Cars tests pass (18 new). Deployed cars_dashboard to domus 2026-12-11; live data has no gas rows yet (12 and 42 mi since Dec 11, under the 100-mi floor), so the table was checked with sample rows injected in the browser at 375 px dark: fits, no overflow. Not committed yet.

## 2026-12-12 — Phantom frunk/trunk "open"; EV overcount (v1.0.66)

- [x] Trace: every false "open" landed in a Tesla Fleet reload burst while the car slept (lock/doors/windows `unknown`, frunk/trunk `open`)
- [x] `fleet.last_real_hatch_state`: an "open" counts only if the lock had a real state within `RELOAD_BURST` (2 s); `ha_recorder.has_real_state_at`
- [x] Energy report + home dashboard EV kWh from `cars_dashboard.charging.charging_kwh_by_hour` (meter, else battery counters); dropped `ev_kwh_for_hour`
- [x] Tests (cars 108, energy 159, home 90, utilities 45); new fleet tests fail on the old code
- [x] Docs, VERSION 1.0.66, CHANGELOG; backlog item removed

### Review
- Live before/after on domus: Irina showed frunk+trunk open (07:56 phantom) → both cars "Locked, everything closed".
- Energy report EV kWh, Dec 1-3: 58.5/110.1/53.9 → 13.6/20.2/14.8; December 270.5 → 102.5 kWh. Aug-Oct also drop 75-120 kWh/month (same overcount). Nov rises 269 → 283 (counter catches charging charger_power missed).
- Off-peak levers: Jim $9.54 → $8.57/yr, Irina $88.70 → $78.75/yr.
- Deployed from homer to domus (energy_report, cars_dashboard, home_dashboard), all three pages regenerated. Scratch dir /tmp/hi-evfix.WoNJ left on domus (harmless).

## 2026-12-12 — Month-by-month plan comparison on the energy report (v1.0.67)

- [x] Check on-peak charging: real (Irina, Dec 10: plugged in ~4 pm, charged 4:36-6:56 pm); Fleet doesn't record the schedule settings
- [x] `sensitivity.shift_ev_to_offpeak(hours, car_keys=None)` shared by the per-car levers and the new table
- [x] `plan_comparison.py`: standard / TOU as used / TOU with charging off-peak per month, on-peak charging kWh
- [x] Render card + note; sensitivity note says levers are within TOU; phone layout hides three columns
- [x] Tests (energy 172, cars 108, home 90); docs, VERSION 1.0.67, CHANGELOG
- [x] Deployed to domus, report regenerated, checked at desktop and 375 px

### Review
- Live totals, Jul 11-Dec 11: standard $603.40, TOU as used $593.28, TOU with charging off-peak $556.66 (saves $46.74); 150 kWh of charging fell on-peak, $36.62 of TOU cost.
