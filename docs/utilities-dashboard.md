# Utilities dashboard

`utilities_dashboard/` generates the **Utilities** page,
`https://domus.ardua.com/utilities/`: electricity, water & sewer, and gas on
one page, with what's happening now (or as recently as each utility's data
allows), this month so far against the same days last month, and 30 days of
daily use.

It is the fifth page in the `site_shared` family (Home, Cigars, Energy,
Utilities, Control): a static page generated on domus every 5 minutes by
cron from HA's recorder database (read-only), served by the `ha-proxy`
nginx container. See `docs/site-shared.md` for the shared nav, theme and
favicon.

## What each card shows, and where it comes from

| | Electricity | Water & sewer | Gas |
|---|---|---|---|
| Source | `rocky_mountain_power:energy_consumption` (imported statistic, kWh) | `sensor.sensus_analytics_billing_usage` read as a register, plus `billing_cost`, `last_read` | `sensor.gas_meter_total` (CCF, `total_increasing`) |
| Freshness | posted once a day, 1–2 days late | hours late, in ~4 h steps | every 15 s to 2.5 min |
| Headline | latest posted day (≥ 20 h reported) | yesterday | yesterday (today so far on the collector's first day) |
| Now | -- | today so far | flowing now (ft³/h over 15 min), today so far |
| Cost | Schedule 1 standard plan, incl. surcharges and tax | water from HA + fixed sewer + whole-bill estimate | Enbridge rate GS, incl. tax |
| Health | `binary_sensor.rocky_mountain_power_sync_problem` | `last_read` age | `binary_sensor.gas_collector_problem` |

The freshness dot next to each "as of" time turns amber and then red at:
electricity 48 h / 72 h, water 8 h / 24 h, gas 20 min / 60 min.

## Real findings from building this (2026-12-11)

- **No page read HA's long-term statistics before.** `energy_report/ha_recorder.py`
  gained a statistics reader (`get_daily_usage`, `get_statistic_hourly_amounts`,
  `get_latest_statistic_time`, `get_numeric_change`). A row's `start_ts` is
  the start of its hour (or 5-minute period); `state` is the value at its
  end and `sum` HA's running total. Hourly rows are used wherever they
  exist, and 5-minute rows only fill the newest, not-yet-compiled hour.
- **Two ways to turn rows into usage.** `MODE_SUM` uses HA's `sum` (gas,
  electricity). `MODE_REGISTER` uses the `state` and treats a decrease as
  the register restarting. Water needs the second: the Sensus
  `billing_usage` sensor resets at each billing cycle (the 9th) but
  declares `last_reset` as the 1st of the month, so HA's `sum` *drops* by
  the whole cycle's use at every reset (−14.03 CCF on 2026-12-09).
  `daily_usage` was the other candidate, but it loses readings posted after
  midnight (0.05 of 0.50 CCF on 12/9).
- **DST days.** Subtracting two aware datetimes that share a `tzinfo`
  gives wall-clock time in Python, i.e. 24 h on a 23- or 25-hour day. Day
  lengths are computed from timestamps; tests cover both 2026 transitions.
- **A brand-new statistic's first hour.** With no earlier hourly row, the
  first hourly row would only be a baseline and its own usage lost; the
  earliest 5-minute row inside it is used as the baseline instead.
  Coverage is measured between data points, so a gap (missing hours) isn't
  counted as covered.
- **RMP leaves hours unreported.** 133 of the 152 days in the RMP archive
  (Jul 11 – Dec 9) are missing 1–6 hours, at scattered times, in the
  archive itself (not an import bug). So a day counts as "posted" at 20 h,
  and the headline says "22 of 24 h reported". The month's totals add an
  estimate for the rest (see "Known limits"); `energy_report/billing.py`
  itself still bills only the hours it's given.
- **The Sensus "meter odometer" was in ft³, not CCF** (the SLC bill read the
  meter at 78 CCF on 12/8; the sensor read 7,986.77 "CCF" on 12/11). Fixed
  2026-12-20; it now reads real CCF (83.8 that day). The page doesn't use
  it.

## Costs

- **Electricity:** `energy_report.billing.compute_schedule1_cost` on the
  month's reported and estimated hours, with the $12 customer charge prorated by days,
  then RMP's surcharges and taxes from `energy_report/bill_charges.py`.
  Those come from the bill for 10/20–11/19/2026 and reproduce its $148.77 to
  the cent (minus a $0.16 lifeline charge and a $0.50 paperless credit, left
  out). They matter: Schedule 1 alone gives $119.31 for that bill, so
  surcharges add about 12% and taxes 11.6% on top. Add a version when a new
  bill's percentages change.
- **Gas:** `utilities_dashboard/gas_tariff.py`, from the Enbridge bill for
  11/14–12/09/2026: $10.2488/DTH × 0.090934 DTH/CCF, $6.75/month basic fee
  (prorated), plus 5.6% sales tax and 6% SLC energy tax: about $1.04/CCF.
  Reproduces that bill to the cent apart from a $0.17 energy-assistance
  charge. Enbridge's gas cost changes quarterly: add a version from each
  new bill.
- **Water & sewer:** water is HA's `billing_cost` for the cycle so far
  (tiers configured in the Sensus integration). The rest of the SLC bill is
  in `utilities_dashboard/slc_tariff.py`, from the bill dated 12/09/2026:
  - **Sewer is fixed per cycle**: $9.58 + $9.84 × 8 flow units = $88.30.
    SLC sets the units each July from December–February water use (the
    bill's own message). Last winter's 7, 9 and 9 CCF average 8.3, which
    fits "rounded average", though that formula is an inference. The card
    says so during December–February.
  - Garbage $34.95, storm water $14.70, street lights $41.05, and a 6%
    franchise fee on water + sewer + storm water. `bill_total(99.66)`
    reproduces the bill's $290.82 exactly.
  - The portal's Services page lists different container fees ($24.09 and
    $8.49) from the ones billed ($26.26 and $8.69); the bill is used.

## HA's own Energy Dashboard (set up 2026-12-20)

Separate from this page: HA's built-in Energy Dashboard (sidebar →
Energy) is configured on domus with all three utilities, so they also
show up in HA itself and the Companion app.

| Energy setting | Statistic | Cost |
|---|---|---|
| Grid consumption | `rocky_mountain_power:energy_consumption` (kWh, hourly, lags 1–2 days) | none: Schedule 1 is tiered, which a flat or entity price can't model; this page has the real figure |
| Gas | `sensor.gas_meter_total` (CCF) | $1.04/CCF fixed, from `gas_tariff.py` with taxes; HA makes `sensor.gas_meter_total_cost`. Excludes the $6.75/month basic fee |
| Water | `sensor.sensus_analytics_meter_odometer` (CCF, since the 2026-12-20 unit fix) | none: SLC's tiers and fixed fees don't fit a flat price; see `sensor.sensus_analytics_billing_cost` |
| Individual device | `sensor.tesla_wall_connector_energy` ("Wall Connector (both cars)") | — |

It was written straight to `.storage/energy` with HA stopped (built from HA
2026.12.2's own `ENERGY_SOURCE_SCHEMA`), not through the UI; editing it in
Settings → Dashboards → Energy works normally from here on. When the gas
tariff changes, update the gas price there too (backlog: re-derive tariffs
from new bills). Statistics before each source's start (gas 2026-12-11,
water 2026-12-20) don't exist, so the graphs begin there.

## File layout

```
utilities_dashboard/
  generate_dashboard.py  -- CLI: reads the recorder, writes index.html, data.json, favicons
  summary.py             -- builds each utility's card (all display text) from the recorder
  render.py              -- page shell; its script lays out cards and bars from data.json
  gas_tariff.py          -- Enbridge rate GS, dated versions
  slc_tariff.py          -- SLC sewer, garbage, storm water, street lights, franchise
  deploy.sh              -- rsync to domus + the manual steps (cron, nginx, ha-proxy)
  tests/                 -- pytest against a fixture recorder database
```

`summary.gas_now()` is the compact "gas right now" reading behind the
home dashboard's Gas Today tile (`docs/home-dashboard.md`).

Every visible string is built once in `summary.py` and shipped in
`data.json`; the page's script only places it, so first paint and the 60 s
refresh can't disagree.

## Setup (domus)

See `utilities_dashboard/deploy.sh`. In short: deploy `site_shared` first,
rsync the package, run it once by hand, add the cron entry (every 5 min),
add an nginx `location /utilities/` block, and recreate `ha-proxy` with one
more read-only bind mount.

Run the tests with any of the page virtualenvs, e.g.
`energy_report/.venv/bin/python -m pytest utilities_dashboard`.

## Known limits

- **Some electricity use is estimated.** RMP never reports some hours (mostly
  2-hour gaps) and doesn't fill them in later (docs/rmp-integration.md), but
  the bill charges for them. The month's usage, cost and comparison add an
  estimate: each missing hour is the average of the nearest reported hour on
  either side (`energy_report/missing_hours.py`), and the card says how much
  was estimated. Gaps over 12 hours are left missing. The headline day and
  daily bars show reported hours only.
  - Against the 10/20–11/19/2026 bill (1,054 kWh metered): 920–940 reported,
    1,051–1,058 with the estimate.
  - Against RMP's 12/28/2026 "energy insights" email for 11/20–12/22/2026
    ($163.34 total, $119 energy; it gives no kWh): 1,065 kWh reported, 1,160
    with the estimate, which prices at $164.02 total and $119.07 energy (one
    400 kWh first block for the cycle, full $12 customer charge). Whole days
    are counted, since the email gives no read times; a day either way moves
    the total by a few dollars. Not yet checked against the bill itself.
  - Don't use that email's appliance breakdown as a check: it puts car
    charging at $8 (about 78 kWh), against 334 kWh in our data (about $34).
  - Hiding known hours and estimating them back: typically within 2% of the
    month, worst 9% (car charging next to a gap).
- Water's daily totals are by the time readings were *posted*, which lags
  use by hours.
- The SLC whole-bill figure uses this cycle's water so far with full-cycle
  fixed charges, so it reads high early in a cycle relative to water.
- History is short: gas starts 2026-12-11 and water 2026-10-10, so
  month-over-month comparisons say "no comparison" until a month exists.
