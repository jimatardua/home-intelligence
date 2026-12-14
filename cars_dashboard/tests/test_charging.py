"""Tests for charging.py: the battery counter, splitting the Wall
Connector's energy between the cars, monthly cost, and the live session."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from cars_dashboard.charging import (
    ASSUMED_CHARGING_EFFICIENCY,
    MAX_HOME_CHARGE_KW,
    WALL_CONNECTED,
    WALL_CONTACTOR,
    WALL_ENERGY,
    WALL_SESSION,
    WALL_STATUS,
    UNATTRIBUTED,
    CarPeriod,
    CounterStep,
    HourCharge,
    attribute_hours,
    battery_kwh_by_hour,
    charging_kwh_by_hour,
    counter_steps,
    daily_charging,
    marginal_charging_cost,
    miles_between,
    plugged_in_car,
    previous_month_start,
    read_hourly_charging,
    read_wall_connector,
    summarize_period,
)
from cars_dashboard.fleet import FLEET_CARS, read_car_status
from energy_report.ha_recorder import NumericSample
from utilities_dashboard.summary import ELECTRICITY_STATISTIC

from .conftest import IRINA, JIM, NOW, TZ, local, parked_car, write_counter


def s(h, m, v):
    return NumericSample(at_local=local(2026, 12, 2, h, m), value=v)


def ts(h, m=0, day=2):
    return local(2026, 12, day, h, m).timestamp()


# --- counter_steps --------------------------------------------------------------


def test_counter_steps_counts_rises_and_takes_the_first_reading_as_baseline():
    steps = counter_steps([s(15, 0, 12.0), s(15, 10, 13.2), s(15, 20, 14.4)])
    assert [round(x.kwh, 6) for x in steps] == [1.2, 1.2]
    assert not any(x.new_session for x in steps)


def test_counter_steps_counts_a_new_session_in_full():
    # Irina's Tesla, 2026-12-02: 12.24 at 15:33, then a new session at 0.22.
    steps = counter_steps([s(15, 33, 12.24), s(15, 38, 0.22), s(15, 49, 1.4)])
    assert steps[0] == CounterStep(ts(15, 33), ts(15, 38), 0.22, True)
    assert steps[1].kwh == pytest.approx(1.18)


def test_counter_steps_ignores_a_small_dip_and_gaps():
    steps = counter_steps([s(1, 0, 10.0), s(1, 10, None), s(1, 20, 9.8), s(1, 30, 10.5)])
    assert [round(x.kwh, 6) for x in steps] == [0.5]  # 10.0 -> 10.5; the dip to 9.8 is noise


def test_counter_steps_restart_at_zero_adds_nothing():
    assert counter_steps([s(1, 0, 10.0), s(1, 10, 0.0), s(1, 20, 0.0)]) == []


def test_counter_steps_unchanged_value_adds_nothing():
    # HA restates a value after an integration reload.
    assert counter_steps([s(1, 0, 6.1), s(1, 10, None), s(1, 20, 6.1)]) == []


# --- battery_kwh_by_hour ----------------------------------------------------------


def test_battery_kwh_by_hour_spreads_short_steps_evenly():
    hours = battery_kwh_by_hour([s(15, 50, 0.0), s(15, 50, 0.0), s(16, 10, 2.4)])
    # 2.4 kWh in 20 min is 7.2 kW, under the home maximum: spread 15:50-16:10.
    assert hours == pytest.approx({ts(15): 1.2, ts(16): 1.2})


def test_battery_kwh_by_hour_cap_applies_only_after_a_long_silence():
    # 45 minutes apart is past regular polling: 1.15 kWh at 11.5 kW is 6 min
    # right after 15:58, all inside 16:00, not spread back into 15:00.
    hours = battery_kwh_by_hour([s(15, 58, 1.0), s(16, 43, 2.15)])
    assert hours == pytest.approx({ts(15): 1.15 * 2 / 6, ts(16): 1.15 * 4 / 6})


def test_battery_kwh_by_hour_places_a_continued_session_just_after_the_earlier_reading():
    # 6.1 at 16:29, then nothing until the car woke at 07:44 reading 6.92: the
    # 0.82 kWh went in right after 16:29 (it finished, then slept).
    samples = [s(16, 29, 6.1), NumericSample(at_local=local(2026, 12, 3, 7, 44), value=6.92)]
    hours = battery_kwh_by_hour(samples)
    assert sum(hours.values()) == pytest.approx(0.82)
    assert set(hours) == {ts(16)}  # 0.82 kWh at 11.5 kW is ~4.3 min, inside 16:00


def test_battery_kwh_by_hour_places_a_new_session_just_before_the_later_reading():
    samples = [s(8, 0, 9.0), NumericSample(at_local=local(2026, 12, 3, 18, 10), value=1.15)]
    hours = battery_kwh_by_hour(samples)
    width_min = 1.15 / MAX_HOME_CHARGE_KW * 60
    assert width_min == pytest.approx(6.0)
    assert hours == pytest.approx({local(2026, 12, 3, 18).timestamp(): 1.15})


# --- attribute_hours ---------------------------------------------------------------


def test_metered_hour_is_split_by_each_battery_share():
    hours = attribute_hours({"jim": {ts(1): 3.0}, "irina": {ts(1): 1.0}}, {ts(1): 8.0}, ts(0), ts(5))
    [h] = hours
    assert h.metered
    assert h.by_car == pytest.approx({"jim": 6.0, "irina": 2.0})
    assert h.battery_by_car == {"jim": 3.0, "irina": 1.0}
    assert h.unattributed == 0.0


def test_metered_energy_no_battery_claimed_is_unattributed():
    [h] = attribute_hours({"jim": {}, "irina": {}}, {ts(1): 0.4}, ts(0), ts(5))
    assert h.by_car == {"jim": 0.0, "irina": 0.0}
    assert h.unattributed == pytest.approx(0.4)
    assert h.total == pytest.approx(0.4)


def test_a_metered_zero_overrides_a_battery_gain_for_wall_energy():
    [h] = attribute_hours({"jim": {ts(1): 1.0}}, {ts(1): 0.0}, ts(0), ts(5))
    assert h.by_car == {"jim": 0.0}
    assert h.battery_by_car == {"jim": 1.0}


def test_unmetered_hour_is_the_battery_gain_over_the_assumed_efficiency():
    [h] = attribute_hours({"jim": {ts(1): 9.0}, "irina": {}}, {}, ts(0), ts(5))
    assert not h.metered
    assert h.by_car == pytest.approx({"jim": 9.0 / ASSUMED_CHARGING_EFFICIENCY, "irina": 0.0})


def test_attribute_hours_keeps_the_window_and_drops_empty_hours():
    hours = attribute_hours({"jim": {ts(1): 1.0, ts(9): 1.0}}, {ts(2): 0.0, ts(3): 2.0}, ts(0), ts(5))
    assert [h.hour_ts for h in hours] == [ts(1), ts(3)]


# --- marginal_charging_cost ------------------------------------------------------------

# Schedule 1 winter (December, rates effective 2026-08-10): 8.7020 c/kWh for the
# first 400 kWh, 11.0852 above.


def test_charging_above_the_tier_is_priced_at_the_upper_tier():
    assert marginal_charging_cost(900, 300, date(2026, 12, 1)) == pytest.approx(300 * 0.110852)


def test_charging_straddling_the_tier_boundary_is_priced_in_both():
    # Without the cars, 350 kWh; with them, 500: 50 at tier 1, 100 at tier 2.
    expected = 50 * 0.087020 + 100 * 0.110852
    assert marginal_charging_cost(500, 150, date(2026, 12, 1)) == pytest.approx(expected)


def test_house_below_the_charging_is_treated_as_all_charging():
    assert marginal_charging_cost(100, 150, date(2026, 12, 1)) == pytest.approx(150 * 0.087020)


def test_month_spanning_a_rate_change_bills_each_side_at_its_own_rates():
    # August 2026: rates changed on the 10th, so 9 of 31 days are old rates
    # and 22 are new. 310 kWh of charging alone, spread evenly, stays inside
    # each side's prorated 400 kWh block.
    expected = 310 * 9 / 31 * 0.093199 + 310 * 22 / 31 * 0.098332
    assert marginal_charging_cost(310, 310, date(2026, 8, 1)) == pytest.approx(expected)


def test_no_tariff_for_the_date_gives_no_cost():
    assert marginal_charging_cost(500, 150, date(2000, 1, 1)) is None


# --- reading and summarizing ----------------------------------------------------------


def _december(recorder, posted_days=(1, 2)):
    """Jim's battery gains 9 kWh on Dec 1 and Irina's 18 on Dec 2; RMP has
    posted 25 kWh an hour for each of `posted_days`."""
    write_counter(recorder, JIM, local(2026, 12, 1, 1, 0), [0.0, 3.0, 6.0, 9.0], every_min=20)
    write_counter(recorder, IRINA, local(2026, 12, 2, 1, 0), [0.0, 6.0, 12.0, 18.0], every_min=40)
    for d in posted_days:
        recorder.hourly(ELECTRICITY_STATISTIC, local(2026, 12, d), [(None, 25.0 * (i + 1) + 25.0 * 24 * (d - 1)) for i in range(24)])


def test_read_hourly_charging_uses_the_counters_without_a_meter(recorder):
    _december(recorder)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, local(2026, 12, 1), NOW)
    assert sum(h.by_car["jim"] for h in hours) == pytest.approx(9.0 / ASSUMED_CHARGING_EFFICIENCY)
    assert sum(h.by_car["irina"] for h in hours) == pytest.approx(18.0 / ASSUMED_CHARGING_EFFICIENCY)
    assert not any(h.metered for h in hours)


def test_read_hourly_charging_prefers_the_meter(recorder):
    write_counter(recorder, IRINA, local(2026, 12, 10, 18, 0), [0.0, 3.5, 7.0], every_min=60)
    # Wall Connector lifetime counter: hourly rows 18:00 and 19:00 (sum column).
    recorder.hourly(WALL_ENERGY, local(2026, 12, 10, 17), [(5970.0, 0.0), (5974.0, 4.0), (5978.0, 8.0)])
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, local(2026, 12, 10), NOW)
    assert [h.metered for h in hours] == [True, True]
    assert sum(h.by_car["irina"] for h in hours) == pytest.approx(8.0)
    assert sum(h.battery_by_car["irina"] for h in hours) == pytest.approx(7.0)


def test_charging_kwh_by_hour_keys_hours_by_epoch_and_names_unattributed(recorder):
    write_counter(recorder, IRINA, local(2026, 12, 10, 18, 0), [0.0, 3.5], every_min=60)
    # 18:00 metered 4.0 (Irina's 3.5 battery kWh claim it all); 19:00
    # metered 1.0 with no battery gain: unattributed.
    recorder.hourly(WALL_ENERGY, local(2026, 12, 10, 17), [(0.0, 0.0), (4.0, 4.0), (5.0, 5.0)])
    by_hour = charging_kwh_by_hour(recorder.conn, FLEET_CARS, local(2026, 12, 10), NOW)
    assert by_hour == {
        local(2026, 12, 10, 18).timestamp(): {"jim": 0.0, "irina": pytest.approx(4.0)},
        local(2026, 12, 10, 19).timestamp(): {"jim": 0.0, "irina": 0.0, UNATTRIBUTED: pytest.approx(1.0)},
    }


def test_charging_kwh_by_hour_keeps_both_hours_when_dst_ends(recorder):
    # 2026-11-01: 1 a.m. happens twice in Denver. Local datetimes for the
    # two compare equal, so the keys must be epoch seconds.
    # Readings every 10 real minutes (aware-datetime arithmetic is wall-clock
    # time and would skip the repeated hour).
    first = local(2026, 11, 1, 1, 0)
    for i in range(13):
        recorder.state(JIM.entity("sensor", "charge_energy_added"), str(float(i)),
                       datetime.fromtimestamp(first.timestamp() + 600 * i, TZ))
    by_hour = charging_kwh_by_hour(recorder.conn, FLEET_CARS, local(2026, 11, 1), local(2026, 11, 1, 6))
    assert [k - first.timestamp() for k in sorted(by_hour)] == [0.0, 3600.0]
    assert sum(h["jim"] for h in by_hour.values()) == pytest.approx(12.0 / ASSUMED_CHARGING_EFFICIENCY)


def test_summarize_period_prices_the_month_and_splits_cost_by_energy(recorder):
    _december(recorder)
    start = local(2026, 12, 1)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, start, NOW)
    p = summarize_period(recorder.conn, FLEET_CARS, "December so far", start, NOW, hours)

    charging = 27.0 / ASSUMED_CHARGING_EFFICIENCY  # 30 kWh
    house = 25.0 * 48  # both posted days; no charging after them
    assert p.total_kwh == pytest.approx(charging)
    assert p.cost == pytest.approx(marginal_charging_cost(house, charging, date(2026, 12, 1)))
    assert p.cars["jim"].cost == pytest.approx(p.cost / 3)
    assert p.cars["irina"].cost == pytest.approx(p.cost * 2 / 3)
    assert p.cars["jim"].battery_kwh == pytest.approx(9.0)
    assert p.estimated
    assert p.cost_note is None


def test_unposted_charging_is_added_to_the_house_usage(recorder):
    _december(recorder, posted_days=(1,))  # RMP hasn't posted Dec 2 yet
    start = local(2026, 12, 1)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, start, NOW)
    p = summarize_period(recorder.conn, FLEET_CARS, "December so far", start, NOW, hours)
    house = 25.0 * 24 + 18.0 / ASSUMED_CHARGING_EFFICIENCY
    assert p.cost == pytest.approx(marginal_charging_cost(house, p.total_kwh, date(2026, 12, 1)))


@pytest.mark.parametrize("odometer_from, jim_driven_share", [
    ((2026, 12, 1, 0, 30), 1.0),  # before Jim's Dec 1 charge: all of it counts
    ((2026, 12, 1, 1, 30), 1.0),  # inside the charge's hour: that hour counts
    ((2026, 12, 1, 12, 0), 0.0),  # after it: none of it set against his miles
])
def test_cost_against_miles_covers_only_the_span_with_miles(recorder, odometer_from, jim_driven_share):
    """A month's cost covers the whole month, but miles only start when the
    odometer did; cost per mile and the gas comparison must use the
    charging of the same span."""
    _december(recorder)
    recorder.state(JIM.car.odometer_entity, "7300.0", local(*odometer_from))
    recorder.state(JIM.car.odometer_entity, "7420.0", local(2026, 12, 10))
    start = local(2026, 12, 1)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, start, NOW)
    p = summarize_period(recorder.conn, FLEET_CARS, "December so far", start, NOW, hours)

    jim = p.cars["jim"]
    assert jim.miles == pytest.approx(120.0)
    assert jim.miles_from == local(*odometer_from)
    assert jim.driven_kwh == pytest.approx(jim.kwh * jim_driven_share)
    assert jim.driven_cost == pytest.approx(jim.cost * jim_driven_share)
    irina = p.cars["irina"]  # no odometer at all: the whole month
    assert irina.miles is None and irina.driven_kwh == irina.kwh and irina.driven_cost == irina.cost


def test_no_posted_usage_leaves_cost_unknown_with_a_note(recorder):
    _december(recorder, posted_days=())
    start = local(2026, 12, 1)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, start, NOW)
    p = summarize_period(recorder.conn, FLEET_CARS, "December so far", start, NOW, hours)
    assert p.cost is None
    assert p.cost_note == "no house usage posted yet"
    assert p.cars["jim"].cost is None
    assert p.cars["jim"].driven_cost is None


def test_a_month_without_charging_costs_nothing(recorder):
    start = local(2026, 11, 1)
    p = summarize_period(recorder.conn, FLEET_CARS, "November", start, local(2026, 12, 1), [])
    assert p.cost == 0.0
    assert p.cars["jim"].cost == 0.0
    assert not p.estimated


def test_efficiency_needs_a_mostly_metered_month():
    def period(kwh, metered, battery):
        return CarPeriod(kwh, metered, battery, None, None, None, driven_kwh=kwh, driven_cost=None)

    assert period(10.0, 9.0, 9.3).efficiency == pytest.approx(0.93)
    assert period(10.0, 7.0, 9.3).efficiency is None
    assert period(0.0, 0.0, 0.0).efficiency is None


def test_miles_between_and_where_odometer_history_starts(recorder):
    odo = JIM.car.odometer_entity
    recorder.state(odo, "7320.3", local(2026, 12, 11, 9))
    recorder.state(odo, "unknown", local(2026, 12, 11, 10))
    recorder.state(odo, "7331.8", local(2026, 12, 11, 14))

    miles, since = miles_between(recorder.conn, JIM, local(2026, 12, 1), NOW)
    assert miles == pytest.approx(11.5)
    assert since == local(2026, 12, 11, 9)

    miles, since = miles_between(recorder.conn, JIM, local(2026, 12, 11, 12), NOW)
    assert miles == pytest.approx(11.5)
    assert since is None

    assert miles_between(recorder.conn, IRINA, local(2026, 12, 1), NOW) == (None, None)


def test_previous_month_start_crosses_the_year():
    assert previous_month_start(date(2026, 1, 15)) == local(2025, 12, 1)
    assert previous_month_start(date(2026, 12, 11)) == local(2026, 11, 1)


def test_daily_charging_fills_every_day_and_flags_estimates():
    hours = [
        HourCharge(local(2026, 12, 9, 23).timestamp(), {"jim": 2.0, "irina": 0.0}, {}, 0.0, metered=False),
        HourCharge(local(2026, 12, 10, 0).timestamp(), {"jim": 1.0, "irina": 3.0}, {}, 0.5, metered=True),
    ]
    days = daily_charging(hours, date(2026, 12, 9), date(2026, 12, 11), ["jim", "irina"])
    assert [d.day for d in days] == [date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)]
    assert days[0].by_car == {"jim": 2.0, "irina": 0.0} and days[0].estimated
    assert days[1].by_car == {"jim": 1.0, "irina": 3.0} and days[1].unattributed == 0.5 and not days[1].estimated
    assert days[2].by_car == {"jim": 0.0, "irina": 0.0}


# --- the Wall Connector now --------------------------------------------------------


def _statuses(recorder):
    return [read_car_status(recorder.conn, car, NOW, None) for car in FLEET_CARS]


def test_plugged_in_car_is_the_one_charging(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    parked_car(recorder, IRINA, local(2026, 12, 11, 9), sensor__charging="charging")
    assert plugged_in_car(_statuses(recorder)) == "Irina's Tesla"


def test_plugged_in_car_falls_back_to_the_one_plugged_in_at_home(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9), sensor__charging="complete")
    parked_car(recorder, IRINA, local(2026, 12, 11, 9))
    assert plugged_in_car(_statuses(recorder)) == "Jim's Tesla"


def test_plugged_in_car_is_unknown_when_ambiguous(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9), sensor__charging="charging")
    parked_car(recorder, IRINA, local(2026, 12, 11, 9), sensor__charging="charging")
    assert plugged_in_car(_statuses(recorder)) is None


def test_wall_connector_charging(recorder):
    parked_car(recorder, JIM, local(2026, 12, 11, 9))
    parked_car(recorder, IRINA, local(2026, 12, 11, 9), sensor__charging="charging")
    recorder.state(WALL_ENERGY, "5981.0", local(2026, 12, 11, 14, 50))
    recorder.state(WALL_STATUS, "charging", local(2026, 12, 11, 13))
    recorder.state(WALL_CONNECTED, "on", local(2026, 12, 11, 13))
    recorder.state(WALL_CONTACTOR, "on", local(2026, 12, 11, 13, 5))
    recorder.state(WALL_SESSION, "12.3", local(2026, 12, 11, 14, 50))

    w = read_wall_connector(recorder.conn, NOW, _statuses(recorder))
    assert w.responding
    assert w.contactor_closed_at == local(2026, 12, 11, 13, 5)
    assert w.session_kwh == 12.3
    assert w.lifetime_kwh == 5981.0
    assert w.car_label == "Irina's Tesla"


def test_wall_connector_not_responding_keeps_only_the_lifetime_total(recorder):
    recorder.state(WALL_ENERGY, "5981.0", local(2026, 12, 11, 14))
    recorder.state(WALL_ENERGY, "unavailable", local(2026, 12, 11, 14, 30))
    recorder.state(WALL_CONTACTOR, "on", local(2026, 12, 11, 13))
    recorder.state(WALL_SESSION, "12.3", local(2026, 12, 11, 14))

    w = read_wall_connector(recorder.conn, NOW, [])
    assert not w.responding
    assert w.contactor_closed_at is None
    assert w.session_kwh is None
    assert w.lifetime_kwh == 5981.0
    assert w.car_label is None


def test_wall_connector_idle(recorder):
    recorder.state(WALL_ENERGY, "5981.0", local(2026, 12, 11, 14))
    recorder.state(WALL_CONNECTED, "off", local(2026, 12, 11, 14))
    recorder.state(WALL_CONTACTOR, "off", local(2026, 12, 11, 14))
    w = read_wall_connector(recorder.conn, NOW, [])
    assert w.vehicle_connected is False
    assert w.contactor_closed_at is None
    assert w.car_label is None


def test_the_month_window_reads_counter_history_from_before_it(recorder):
    # A session that began Nov 30 and carried past midnight: only the
    # December part counts in December.
    write_counter(recorder, JIM, local(2026, 11, 30, 23, 40), [0.0, 1.2, 2.4, 3.6], every_min=10)
    hours = read_hourly_charging(recorder.conn, FLEET_CARS, local(2026, 12, 1), NOW)
    # Readings 23:40, 23:50, 00:00, 00:10: the first two steps are November,
    # only 00:00-00:10 is December.
    assert sum(h.battery_by_car["jim"] for h in hours) == pytest.approx(1.2)
    assert min(h.hour_ts for h in hours) == local(2026, 12, 1).timestamp()
