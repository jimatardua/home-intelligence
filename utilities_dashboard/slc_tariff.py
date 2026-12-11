"""Salt Lake City Public Utilities charges other than metered water.

Water itself is priced by the Sensus Analytics integration in Home
Assistant (`sensor.sensus_analytics_billing_cost`, tiers configured there --
see docs/sensus-analytics-water.md); this module covers the rest of the SLC
bill, read from the bill dated 12/09/2026 (service 11/9-12/8/2026) and its
"Charge Details" page:

- **Sewer is not metered month to month.** Monthly fee $9.58, plus a flow
  charge of $9.84 x a fixed number of units (8 on this bill). The bill
  says: "Sewer charges effective in July are based on your water
  consumption from December through February." Last winter's billed use
  (Dec 7, Jan 9, Feb 9 CCF) averages 8.3, consistent with 8 units being
  the rounded Dec-Feb monthly average -- an inference, not SLC's stated
  formula. So this winter's water use sets sewer from July 2027.
- Garbage $34.95 (40-gal $26.26 + 35-gal glass $8.69), storm water $14.70,
  street lights $41.05 ($33.26 enhanced + $7.79 residential): flat. The
  90-gal recycling and yard-waste cans are $0. The portal's "Services" page
  lists different container fees ($24.09 garbage, $8.49 glass, 2026-12-11);
  the ratios to the billed amounts differ (1.09x, 1.02x), so it isn't one
  surcharge -- the bill is what's charged, so its figures are used.
- Franchise fee: 6% of water + sewer + storm water ($202.66 -> $12.16,
  exact to the cent on this bill).

Dated versions, like energy_report/tariffs.py, so a new bill's rates don't
re-price older cycles. Add a version when a bill's charges change.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class SlcChargesVersion:
    effective_start: date
    sewer_monthly_fee: float
    sewer_flow_rate_per_unit: float
    sewer_flow_units: float  # fixed per cycle; reset each July from Dec-Feb use
    garbage: float
    storm_water: float
    street_lights: float
    franchise_rate: float  # applied to water + sewer + storm water

    @property
    def sewer_per_cycle(self) -> float:
        return self.sewer_monthly_fee + self.sewer_flow_rate_per_unit * self.sewer_flow_units

    def bill_total(self, water_dollars: float) -> float:
        """A full cycle's bill for a given water charge (fee + tiers)."""
        franchise = self.franchise_rate * (water_dollars + self.sewer_per_cycle + self.storm_water)
        return (
            water_dollars
            + self.sewer_per_cycle
            + self.garbage
            + self.storm_water
            + self.street_lights
            + franchise
        )


SLC_CHARGES_VERSIONS: list[SlcChargesVersion] = sorted(
    [
        SlcChargesVersion(
            effective_start=date(2026, 11, 9),
            sewer_monthly_fee=9.58,
            sewer_flow_rate_per_unit=9.84,
            sewer_flow_units=8,
            garbage=34.95,
            storm_water=14.70,
            street_lights=41.05,
            franchise_rate=0.06,
        ),
    ],
    key=lambda v: v.effective_start,
)

# The winter months whose water use sets the following July's sewer units.
SEWER_BASIS_MONTHS = (12, 1, 2)


class NoSlcChargesError(Exception):
    """No SLC charges version covers the requested date."""


def slc_charges_for_date(d: date) -> SlcChargesVersion:
    applicable = [v for v in SLC_CHARGES_VERSIONS if v.effective_start <= d]
    if not applicable:
        raise NoSlcChargesError(f"no SLC charges version in effect on {d}")
    return applicable[-1]


def in_sewer_basis_period(d: date) -> bool:
    return d.month in SEWER_BASIS_MONTHS
