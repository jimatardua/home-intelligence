"""What Rocky Mountain Power adds to Schedule 1's energy and customer charges:
percentage surcharges, then taxes.

tariffs.py has the published Schedule 1 prices; a real bill runs about 25%
higher. Dated versions, like tariffs.py, because the surcharges are refiled
separately from the energy prices: add a version from a bill whenever a
percentage changes.

The first version is read from the bill for 10/20-11/19/2026 (1,054 kWh,
$148.77). The bill prints each percentage but not what it applies to; the
bases below are the ones that reproduce every line to the cent:

- on the energy charge: Renewable Energy Adjustment -0.53%, Energy Balancing
  Account 7.63%
- on energy after those two: Customer Efficiency Services 3.84%
- on energy + customer charge: Schedule 92 Deferral 1.78%, Electric Vehicle
  Infrastructure 0.17% (this one's base is a guess: either base gives $0.20)
- on all of the above: municipal energy tax 6%, Utah sales tax 5.6%

Left out, as not usage-based and under 0.3% of the bill together: the $0.16
Home Electric Lifeline charge (untaxed) and the $0.50 paperless credit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class BillChargesVersion:
    effective_start: date
    renewable_energy_adjustment: float
    energy_balancing_account: float
    customer_efficiency_services: float
    schedule_92_deferral: float
    ev_infrastructure: float
    municipal_energy_tax: float
    sales_tax: float

    def total_dollars(self, energy_dollars: float, customer_charge_dollars: float) -> float:
        """The billed amount, surcharges and taxes included, for Schedule 1
        energy and customer charges."""
        adjusted_energy = energy_dollars * (1 + self.renewable_energy_adjustment + self.energy_balancing_account)
        schedule_1 = energy_dollars + customer_charge_dollars
        before_tax = (
            customer_charge_dollars
            + adjusted_energy * (1 + self.customer_efficiency_services)
            + schedule_1 * (self.schedule_92_deferral + self.ev_infrastructure)
        )
        return before_tax * (1 + self.municipal_energy_tax + self.sales_tax)


BILL_CHARGES_VERSIONS: list[BillChargesVersion] = sorted(
    [
        BillChargesVersion(
            effective_start=date(2026, 10, 20),
            renewable_energy_adjustment=-0.0053,
            energy_balancing_account=0.0763,
            customer_efficiency_services=0.0384,
            schedule_92_deferral=0.0178,
            ev_infrastructure=0.0017,
            municipal_energy_tax=0.06,
            sales_tax=0.056,
        ),
    ],
    key=lambda v: v.effective_start,
)


class NoBillChargesError(Exception):
    """No bill has been read that covers the requested date."""


def bill_charges_for_date(d: date) -> BillChargesVersion:
    applicable = [v for v in BILL_CHARGES_VERSIONS if v.effective_start <= d]
    if not applicable:
        raise NoBillChargesError(f"no RMP bill charges known for {d}")
    return applicable[-1]
