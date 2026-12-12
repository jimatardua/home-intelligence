"""Splits each hour's whole-house usage into A/C, EV charging, and "other."

A/C isn't separately metered: it's estimated from on/off timing at nameplate
power. EV charging comes in already computed per hour (callers use
cars_dashboard.charging.charging_kwh_by_hour: the Wall Connector's meter
where it has the hour, else the cars' charge_energy_added counters). Both
are subtracted from the real whole-house RMP reading. "Other/baseline"
is deliberately a residual, not a separately-measured category: whenever
A/C or EV data has a gap (sensor unknown/unavailable), that stretch's
energy falls into "other" by default rather than being guessed at. This is
the correct conservative behavior, not a bug -- "other" always means
"not confidently attributed," which includes both genuine baseline load
(lighting, refrigeration, etc.) and any mis-attribution during a data gap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .ha_recorder import OnOffInterval

# Lennox XC14-060 nameplate: compressor RLA 26.4A + fan FLA 1.8A = 28.2A at
# 230V x ~0.9 assumed power factor. Nameplate-derived, not measured -- see
# docs/tou-report.md for the derivation and why this was chosen over
# statistical estimation from usage spikes.
AC_ESTIMATED_KW = 5.8


@dataclass(frozen=True)
class HourDisaggregation:
    hour_start: datetime
    total_kwh: float | None  # None if RMP itself has no reading for this hour
    ac_kwh: float
    ev_kwh: dict[str, float]  # per car name/entity, e.g. {"jim": 0.4, "irina": 0.0}
    other_kwh: float | None  # None if total_kwh is None (nothing to subtract from)
    negative_other_flag: bool  # True if ac+ev estimate exceeded total_kwh (clamped to 0)


def _overlap_hours(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> float:
    """Overlap between two time spans, in hours (0 if no overlap)."""
    start = max(a_start, b_start)
    end = min(a_end, b_end)
    return max((end - start).total_seconds() / 3600.0, 0.0)


def ac_kwh_for_hour(
    intervals: list[OnOffInterval], hour_start: datetime, ac_kw: float = AC_ESTIMATED_KW
) -> float:
    """A/C energy for [hour_start, hour_start+1h) from on/off intervals."""
    hour_end = hour_start + timedelta(hours=1)
    on_hours = sum(
        _overlap_hours(iv.start_local, iv.end_local, hour_start, hour_end)
        for iv in intervals
        if iv.is_on
    )
    return on_hours * ac_kw


def disaggregate_hour(
    hour_start: datetime,
    total_kwh: float | None,
    ac_intervals: list[OnOffInterval],
    ev_kwh: dict[str, float],
) -> HourDisaggregation:
    """`ev_kwh`: the hour's charging per car key (empty if none)."""
    ac_kwh = ac_kwh_for_hour(ac_intervals, hour_start)
    ev_kwh = dict(ev_kwh)

    if total_kwh is None:
        return HourDisaggregation(
            hour_start=hour_start,
            total_kwh=None,
            ac_kwh=ac_kwh,
            ev_kwh=ev_kwh,
            other_kwh=None,
            negative_other_flag=False,
        )

    accounted = ac_kwh + sum(ev_kwh.values())
    other_kwh = total_kwh - accounted
    negative_flag = other_kwh < 0
    if negative_flag:
        other_kwh = 0.0

    return HourDisaggregation(
        hour_start=hour_start,
        total_kwh=total_kwh,
        ac_kwh=ac_kwh,
        ev_kwh=ev_kwh,
        other_kwh=other_kwh,
        negative_other_flag=negative_flag,
    )
