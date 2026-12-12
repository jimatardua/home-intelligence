"""What the same miles would have cost in a gas car.

Each Tesla is compared with a current equivalent of the gas car it
replaced (Jim's choice, 2026-12-11: like-for-like rather than the old cars
themselves):

- Jim's Tesla replaced a 2013 BMW 528i. Its current equivalent is the
  2025 BMW 530i xDrive: EPA 27 city / 35 highway / 30 combined, premium.
  (The rear-drive 530i is 31 combined; xDrive is an assumption.)
- Irina's Tesla replaced a 2018 RAV4 AWD (gas). The comparison is a 2023
  RAV4 XLE AWD: EPA 27 city / 33 highway. AWD trims run 28-30 combined;
  EPA's own weighting (55% city, 45% highway, harmonic) gives 29. Regular.

fueleconomy.gov refused connections from this machine, so those ratings
come from listings that quote them (Kelley Blue Book, CarMax, CarGurus,
California's DriveClean). Worth a spot-check on fueleconomy.gov.

Pump prices are hand-maintained with an as-of date, like the utility
tariffs: AAA's Salt Lake City metro average (gasprices.aaa.com, Utah).
Add a row to GAS_PRICES when refreshing; a month uses the newest price on
or before its last day, so history keeps the price that applied then.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

Grade = Literal["regular", "premium"]


@dataclass(frozen=True)
class GasCar:
    label: str
    mpg: float  # EPA combined
    grade: Grade


@dataclass(frozen=True)
class GasPrice:
    as_of: date
    regular: float  # $/gallon
    premium: float

    def per_gallon(self, grade: Grade) -> float:
        return self.premium if grade == "premium" else self.regular


GAS_TWINS: dict[str, GasCar] = {
    "jim": GasCar("2025 BMW 530i xDrive", 30.0, "premium"),
    "irina": GasCar("2023 Toyota RAV4 AWD", 29.0, "regular"),
}

# AAA, Salt Lake City metro average. Oldest first.
GAS_PRICES: tuple[GasPrice, ...] = (
    GasPrice(date(2026, 12, 11), regular=3.1939, premium=3.7529),
)


def gas_price_for(day: date, prices: tuple[GasPrice, ...] = GAS_PRICES) -> GasPrice:
    """The newest price on or before `day`; the oldest one if `day` is
    earlier than all of them (better than no comparison, and the page
    shows the as-of date)."""
    if not prices:
        raise ValueError("no gas prices")
    earlier = [p for p in prices if p.as_of <= day]
    return max(earlier, key=lambda p: p.as_of) if earlier else min(prices, key=lambda p: p.as_of)


def gas_cost(miles: float, car: GasCar, price: GasPrice) -> float:
    return miles / car.mpg * price.per_gallon(car.grade)
