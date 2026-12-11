from __future__ import annotations

from datetime import date

import pytest

from utilities_dashboard.slc_tariff import (
    NoSlcChargesError,
    in_sewer_basis_period,
    slc_charges_for_date,
)


def test_sewer_matches_the_12_09_2026_bill():
    assert slc_charges_for_date(date(2026, 12, 9)).sewer_per_cycle == pytest.approx(88.30)


def test_bill_total_reproduces_the_12_09_2026_bill():
    # Water $99.66 (14 CCF) -> $290.82 total, franchise $12.16.
    assert slc_charges_for_date(date(2026, 12, 9)).bill_total(99.66) == pytest.approx(290.82, abs=0.005)


def test_dates_before_the_first_version_raise():
    with pytest.raises(NoSlcChargesError):
        slc_charges_for_date(date(2026, 11, 8))


@pytest.mark.parametrize(
    "d, expected",
    [(date(2026, 12, 1), True), (date(2027, 1, 15), True), (date(2027, 2, 28), True),
     (date(2027, 3, 1), False), (date(2026, 11, 30), False)],
)
def test_sewer_basis_period_is_december_through_february(d, expected):
    assert in_sewer_basis_period(d) is expected
