from __future__ import annotations

from datetime import date

import pytest

from utilities_dashboard.gas_tariff import (
    NoGasTariffError,
    estimate_gas_cost,
    gas_tariff_for_date,
)


def test_reproduces_the_12_09_2026_bill():
    # 137 CCF over the 26-day period, plus a full month's basic fee:
    # gas $128.11 + fee $6.75, taxes $7.55 + $8.09 = $150.50 (the bill's
    # $150.67 also has a $0.17 energy-assistance charge, left out).
    tariff = gas_tariff_for_date(date(2026, 12, 9))
    gas = 12.5 * tariff.dollars_per_dth  # Enbridge bills DTH rounded to 0.1
    taxed = (gas + tariff.basic_fee_dollars_per_month) * tariff.tax_multiplier

    assert round(gas, 2) == 128.11
    assert round(taxed, 2) == pytest.approx(150.50, abs=0.01)


def test_rate_per_ccf_with_taxes_is_about_a_dollar_four():
    assert gas_tariff_for_date(date(2026, 12, 11)).dollars_per_ccf_with_taxes == pytest.approx(1.040, abs=0.001)


def test_estimate_prorates_the_monthly_fee_by_days():
    estimate = estimate_gas_cost(10.0, date(2026, 12, 15), days_covered=15.5)

    tariff = gas_tariff_for_date(date(2026, 12, 15))
    assert estimate.usage_dollars == pytest.approx(10 * tariff.dollars_per_ccf_with_taxes)
    assert estimate.fee_dollars == pytest.approx(6.75 * 0.5 * tariff.tax_multiplier)
    assert estimate.total_dollars == pytest.approx(estimate.usage_dollars + estimate.fee_dollars)


def test_fee_never_exceeds_one_month():
    estimate = estimate_gas_cost(0.0, date(2026, 12, 1), days_covered=40)

    assert estimate.fee_dollars == pytest.approx(6.75 * gas_tariff_for_date(date(2026, 12, 1)).tax_multiplier)


def test_dates_before_the_first_version_raise():
    with pytest.raises(NoGasTariffError):
        gas_tariff_for_date(date(2026, 11, 13))


@pytest.mark.parametrize("ccf, days", [(-1.0, 1.0), (1.0, -1.0)])
def test_negative_inputs_are_rejected(ccf, days):
    with pytest.raises(ValueError):
        estimate_gas_cost(ccf, date(2026, 12, 11), days)
