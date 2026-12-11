"""Enbridge Gas Utah residential (rate GS) charges, for estimating gas cost.

Dated versions, like energy_report/tariffs.py: each estimate looks up the
version in force for the month being priced, so adding a new bill's rates
never re-prices past months. Enbridge's gas cost is a pass-through that
changes quarterly, and the CCF-to-dekatherm multiplier (heat content and
pressure) changes from bill to bill, so add a version from each new bill.

The first version is read from the bill for 11/14-12/09/2026:
- "Charge for Gas Used (Avg cost per DTH $10.24880)": 12.5 DTH -> $128.11.
  This is Enbridge's blended average; GS has volume blocks, so a much
  larger or smaller month can average differently.
- Volume multiplier 0.090934 DTH per CCF (137 CCF -> 12.5 DTH billed).
- Basic service fee $6.75 per month.
- Utah sales tax 5.6% and Salt Lake City municipal energy tax 6%, both on
  gas charge + basic fee ($7.55 and $8.09 on $134.86 -- checked to the cent).
- The $0.17 energy-assistance charge is left out (it is not usage-based and
  is under 0.2% of the bill).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class GasTariffVersion:
    effective_start: date
    dollars_per_dth: float
    dth_per_ccf: float
    basic_fee_dollars_per_month: float
    sales_tax_rate: float
    municipal_energy_tax_rate: float

    @property
    def tax_multiplier(self) -> float:
        return 1.0 + self.sales_tax_rate + self.municipal_energy_tax_rate

    @property
    def dollars_per_ccf_with_taxes(self) -> float:
        return self.dollars_per_dth * self.dth_per_ccf * self.tax_multiplier


GAS_TARIFF_VERSIONS: list[GasTariffVersion] = sorted(
    [
        GasTariffVersion(
            effective_start=date(2026, 11, 14),
            dollars_per_dth=10.24880,
            dth_per_ccf=0.090934,
            basic_fee_dollars_per_month=6.75,
            sales_tax_rate=0.056,
            municipal_energy_tax_rate=0.06,
        ),
    ],
    key=lambda v: v.effective_start,
)


class NoGasTariffError(Exception):
    """No gas tariff version covers the requested date."""


def gas_tariff_for_date(d: date) -> GasTariffVersion:
    applicable = [v for v in GAS_TARIFF_VERSIONS if v.effective_start <= d]
    if not applicable:
        raise NoGasTariffError(f"no gas tariff version in effect on {d}")
    return applicable[-1]


@dataclass(frozen=True)
class GasCostEstimate:
    usage_dollars: float  # gas used, taxes included
    fee_dollars: float  # basic fee for the days covered, taxes included

    @property
    def total_dollars(self) -> float:
        return self.usage_dollars + self.fee_dollars


def estimate_gas_cost(ccf: float, month_day: date, days_covered: float) -> GasCostEstimate:
    """Estimated charges for `ccf` used during `days_covered` days of the
    calendar month containing `month_day`. The monthly fee is prorated by
    days so a month-to-date figure doesn't front-load it."""
    if ccf < 0 or days_covered < 0:
        raise ValueError("ccf and days_covered must not be negative")
    tariff = gas_tariff_for_date(month_day)
    days_in_month = calendar.monthrange(month_day.year, month_day.month)[1]
    fee = tariff.basic_fee_dollars_per_month * min(days_covered / days_in_month, 1.0)
    return GasCostEstimate(
        usage_dollars=ccf * tariff.dollars_per_ccf_with_taxes,
        fee_dollars=fee * tariff.tax_multiplier,
    )
