"""The gas-car comparison's inputs: twins, pump prices, and the arithmetic."""

from __future__ import annotations

from datetime import date

import pytest

from cars_dashboard.fleet import FLEET_CARS
from cars_dashboard.gas import GAS_PRICES, GAS_TWINS, GasCar, GasPrice, gas_cost, gas_price_for

DEC = GasPrice(date(2026, 12, 11), regular=3.19, premium=3.75)
JAN = GasPrice(date(2027, 1, 15), regular=3.40, premium=3.95)


def test_every_car_has_a_gas_twin():
    assert {c.key for c in FLEET_CARS} == set(GAS_TWINS)


def test_the_chosen_twins():
    # Jim's choice, 2026-12-11: current equivalents of the cars replaced.
    assert GAS_TWINS["jim"] == GasCar("2025 BMW 530i xDrive", 30.0, "premium")
    assert GAS_TWINS["irina"] == GasCar("2023 Toyota RAV4 AWD", 29.0, "regular")


def test_prices_are_oldest_first_and_sane():
    days = [p.as_of for p in GAS_PRICES]
    assert days == sorted(days) and len(set(days)) == len(days)
    for p in GAS_PRICES:
        assert 1.0 < p.regular < p.premium < 10.0


@pytest.mark.parametrize("day, expected", [
    (date(2026, 11, 30), DEC),  # before every price: the oldest
    (date(2026, 12, 11), DEC),  # the as-of day itself
    (date(2027, 1, 14), DEC),
    (date(2027, 1, 15), JAN),
    (date(2027, 6, 1), JAN),
])
def test_gas_price_for_takes_the_newest_on_or_before(day, expected):
    assert gas_price_for(day, (DEC, JAN)) == expected
    assert gas_price_for(day, (JAN, DEC)) == expected  # order doesn't matter


def test_gas_price_for_needs_a_price():
    with pytest.raises(ValueError):
        gas_price_for(date(2026, 12, 11), ())


def test_gas_cost_uses_the_cars_grade():
    bmw = GasCar("BMW", 30.0, "premium")
    rav4 = GasCar("RAV4", 29.0, "regular")
    assert gas_cost(300.0, bmw, DEC) == pytest.approx(10 * 3.75)
    assert gas_cost(290.0, rav4, DEC) == pytest.approx(10 * 3.19)
    assert gas_cost(0.0, bmw, DEC) == 0.0
