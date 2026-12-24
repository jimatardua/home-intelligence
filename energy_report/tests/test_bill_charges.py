from __future__ import annotations

from datetime import date

import pytest

from energy_report.bill_charges import NoBillChargesError, bill_charges_for_date
from energy_report.tariffs import tariff_for_date

# The real bill for 10/20-11/19/2026: 1,054 kWh, $148.77.
BILL_START = date(2026, 10, 20)
BILL_TOTAL = 148.77
LIFELINE = 0.16  # untaxed, left out of the estimate
PAPERLESS_CREDIT = 0.50  # before tax, left out of the estimate


def _bill_energy_dollars() -> float:
    tariff = tariff_for_date(BILL_START)
    return (400 * tariff.standard_winter_tier1_cents + 654 * tariff.standard_winter_tier2_cents) / 100


def test_tariff_reproduces_the_bills_energy_charge():
    assert _bill_energy_dollars() == pytest.approx(34.81 + 72.50, abs=0.01)


def test_reproduces_the_real_bill():
    charges = bill_charges_for_date(BILL_START)
    tax = 1 + charges.municipal_energy_tax + charges.sales_tax
    expected = BILL_TOTAL - LIFELINE + PAPERLESS_CREDIT * tax

    assert charges.total_dollars(_bill_energy_dollars(), 12.00) == pytest.approx(expected, abs=0.02)


def test_zero_use_still_bills_the_customer_charge_with_surcharges_and_tax():
    assert bill_charges_for_date(BILL_START).total_dollars(0, 12.00) == pytest.approx(12 * 1.0195 * 1.116)


def test_dates_before_the_first_bill_are_not_guessed():
    with pytest.raises(NoBillChargesError):
        bill_charges_for_date(date(2026, 10, 19))
