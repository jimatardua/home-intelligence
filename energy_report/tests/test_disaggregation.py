"""Tests for disaggregation.py -- A/C, EV, and residual "other" splitting."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from energy_report.disaggregation import (
    AC_ESTIMATED_KW,
    ac_kwh_for_hour,
    disaggregate_hour,
)
from energy_report.ha_recorder import OnOffInterval

TZ = ZoneInfo("America/Denver")


def _dt(h, m=0) -> datetime:
    return datetime(2026, 7, 13, h, m, tzinfo=TZ)


def test_ac_kwh_for_hour_full_hour_on():
    intervals = [OnOffInterval(start_local=_dt(13), end_local=_dt(15), is_on=True)]
    assert ac_kwh_for_hour(intervals, _dt(14)) == pytest.approx(AC_ESTIMATED_KW)


def test_ac_kwh_for_hour_partial_overlap():
    # On for only the first 30 minutes of the target hour.
    intervals = [OnOffInterval(start_local=_dt(14), end_local=_dt(14, 30), is_on=True)]
    assert ac_kwh_for_hour(intervals, _dt(14)) == pytest.approx(AC_ESTIMATED_KW * 0.5)


def test_ac_kwh_for_hour_off_interval_contributes_nothing():
    intervals = [OnOffInterval(start_local=_dt(14), end_local=_dt(15), is_on=False)]
    assert ac_kwh_for_hour(intervals, _dt(14)) == 0.0


def test_ac_kwh_for_hour_no_overlap():
    intervals = [OnOffInterval(start_local=_dt(10), end_local=_dt(11), is_on=True)]
    assert ac_kwh_for_hour(intervals, _dt(14)) == 0.0


def test_disaggregate_hour_splits_total_correctly():
    ac_intervals = [OnOffInterval(start_local=_dt(14), end_local=_dt(15), is_on=True)]
    result = disaggregate_hour(_dt(14), total_kwh=10.0, ac_intervals=ac_intervals, ev_kwh={"jim": 2.0, "irina": 0.0})
    assert result.ac_kwh == pytest.approx(AC_ESTIMATED_KW)
    assert result.ev_kwh["jim"] == pytest.approx(2.0)
    assert result.other_kwh == pytest.approx(10.0 - AC_ESTIMATED_KW - 2.0)
    assert not result.negative_other_flag


def test_disaggregate_hour_missing_total_is_none_not_zero():
    result = disaggregate_hour(_dt(14), total_kwh=None, ac_intervals=[], ev_kwh={})
    assert result.total_kwh is None
    assert result.other_kwh is None
    assert not result.negative_other_flag


def test_disaggregate_hour_clamps_negative_other_and_flags_it():
    # AC + EV estimate (5.8 + 6.0 = 11.8) exceeds the real total (10.0) --
    # estimation error, not a real negative baseline load.
    ac_intervals = [OnOffInterval(start_local=_dt(14), end_local=_dt(15), is_on=True)]
    result = disaggregate_hour(_dt(14), total_kwh=10.0, ac_intervals=ac_intervals, ev_kwh={"jim": 6.0})
    assert result.other_kwh == 0.0
    assert result.negative_other_flag is True


def test_disaggregate_hour_no_ac_or_ev_data_all_other():
    result = disaggregate_hour(_dt(14), total_kwh=1.5, ac_intervals=[], ev_kwh={})
    assert result.ac_kwh == 0.0
    assert result.ev_kwh == {}
    assert result.other_kwh == pytest.approx(1.5)
    assert not result.negative_other_flag
