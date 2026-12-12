"""Month-by-month plan comparison: what each month of real usage cost on
the standard plan, what it would have cost on TOU as the house actually
used it, and on TOU with every bit of car charging moved off-peak.

The third column is the one that matters for a switch: both cars are
scheduled to charge off-peak (Jim, 2026-12-12), so under TOU the charging
would be expected off-peak. But charging does land in TOU's on-peak window
(weekdays 6-10 pm), e.g. Irina's car charging from plug-in at 4:36 pm to
6:56 pm on 2026-12-10, so the on-peak charging is shown as its own column:
it's what the schedule would have to catch to earn the third column.

Every total includes the customer charge; none includes taxes or fees.
Calendar months approximate RMP's billing cycle (see billing.py). A month
the data only partly covers is priced as observed, never scaled up.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from .billing import MonthlyCost
from .disaggregation import HourDisaggregation
from .sensitivity import BillableHour, billable_hours_from_disaggregation, shift_ev_to_offpeak, tou_energy_cost_from_billable


@dataclass(frozen=True)
class PlanMonth:
    year: int
    month: int
    days_observed: int
    total_kwh: float
    ev_onpeak_kwh: float  # charging that fell in TOU's on-peak window
    standard: float  # Schedule 1 standard, customer charge included
    tou: float  # TOU option, the same hours as actually used
    tou_ev_offpeak: float  # TOU option, all of that charging moved off-peak

    @property
    def days_in_month(self) -> int:
        return calendar.monthrange(self.year, self.month)[1]

    @property
    def partial(self) -> bool:
        return self.days_observed < self.days_in_month

    @property
    def label(self) -> str:
        return date(self.year, self.month, 1).strftime("%b %Y")


def _by_month(billable: list[BillableHour]) -> dict[tuple[int, int], list[BillableHour]]:
    grouped: dict[tuple[int, int], list[BillableHour]] = defaultdict(list)
    for b in billable:
        grouped[(b.hour_start.year, b.hour_start.month)].append(b)
    return grouped


def compare_plans_by_month(
    hours: list[HourDisaggregation],
    schedule1_months: list[MonthlyCost],
    tou_months: list[MonthlyCost],
    observed_days: set[date],
) -> list[PlanMonth]:
    """One PlanMonth per month in `schedule1_months`, oldest first.

    `tou` is compute_tou_cost's own figure. `tou_ev_offpeak` re-prices the
    same hours with shift_ev_to_offpeak (every car), adding the month's
    customer charge; with nothing to shift it equals `tou`.
    """
    baseline = _by_month(billable_hours_from_disaggregation(hours))
    shifted = _by_month(shift_ev_to_offpeak(hours) or billable_hours_from_disaggregation(hours))
    tou_by_month = {(m.year, m.month): m for m in tou_months}

    result: list[PlanMonth] = []
    for s1 in schedule1_months:
        key = (s1.year, s1.month)
        tou = tou_by_month[key]
        month_shifted = shifted.get(key, [])
        result.append(
            PlanMonth(
                year=s1.year,
                month=s1.month,
                days_observed=sum(1 for d in observed_days if (d.year, d.month) == key),
                total_kwh=s1.total_kwh,
                ev_onpeak_kwh=sum(b.onpeak_kwh for b in baseline.get(key, []))
                - sum(b.onpeak_kwh for b in month_shifted),
                standard=s1.total_cost_dollars,
                tou=tou.total_cost_dollars,
                tou_ev_offpeak=tou_energy_cost_from_billable(month_shifted) + tou.customer_charge_dollars,
            )
        )
    return result
