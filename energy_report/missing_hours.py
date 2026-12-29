"""Estimates the hours Rocky Mountain Power never reports.

RMP leaves hours out of most days and doesn't fill them in later
(docs/rmp-integration.md), but the meter still counted them and the bill
charges for them. Each missing hour is estimated as the average of the
nearest reported hour on either side.

Checked 2026-12-23 against real data: for the bill of 10/20-11/19/2026
(1,054 kWh metered, 920-940 reported) this gives 1,051-1,057. Hiding known
hours in the same pattern and estimating them back, a month's total was
typically within 2% (worst 9%, when a hidden hour was car charging), with
almost no bias. Hour-of-day and whole-month averages did no better.
"""

from __future__ import annotations

from bisect import bisect_left
from datetime import datetime

HOUR_SECONDS = 3600

# Longer gaps are an outage of the sync rather than RMP's usual dropped
# hours, and two hours either side say little about a whole missing day, so
# those stay missing.
MAX_GAP_HOURS = 12


def estimate_missing_hours(
    reported: list[tuple[datetime, float]], start: datetime, end: datetime
) -> list[tuple[datetime, float]]:
    """(hour start, estimated kWh) for each hour in [start, end) that isn't in
    `reported`, in order. `reported` may reach outside the window; its hours
    there serve as neighbors for gaps at the window's edges. A gap open on
    one side (nothing reported yet after it) uses the side it has.

    Works on timestamps, so a 25-hour day has 25 hours to report.
    """
    by_hour = {int(at.timestamp()) // HOUR_SECONDS: kwh for at, kwh in reported}
    hours = sorted(by_hour)
    first_hour, end_hour = int(start.timestamp()) // HOUR_SECONDS, int(end.timestamp()) // HOUR_SECONDS

    estimates: list[tuple[datetime, float]] = []
    for hour in range(first_hour, end_hour):
        if hour in by_hour:
            continue
        i = bisect_left(hours, hour)
        before = hours[i - 1] if i > 0 else None
        after = hours[i] if i < len(hours) else None
        # A gap with nothing reported beyond it is measured to the window's edge.
        gap_start = first_hour if before is None else before + 1
        gap_end = end_hour if after is None else after
        if gap_end - gap_start > MAX_GAP_HOURS:
            continue
        neighbors = [by_hour[h] for h in (before, after) if h is not None]
        if neighbors:
            at = datetime.fromtimestamp(hour * HOUR_SECONDS, start.tzinfo)
            estimates.append((at, sum(neighbors) / len(neighbors)))
    return estimates
