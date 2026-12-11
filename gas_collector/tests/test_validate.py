from __future__ import annotations

from gas_collector.config import MeterConfig
from gas_collector.parse import Reading
from gas_collector.validate import ValidatorState, Verdict, apply_reading, is_plausible_successor

CONFIG = MeterConfig()  # 400 ft³/h, 1 ft³/count -> 400 counts/hour max


def _feed(readings: list[Reading]) -> tuple[ValidatorState, list[Verdict]]:
    state = ValidatorState()
    verdicts = []
    for reading in readings:
        state, verdict = apply_reading(state, reading, CONFIG)
        verdicts.append(verdict)
    return state, verdicts


def test_first_reading_is_accepted():
    state, verdict = apply_reading(ValidatorState(), Reading(178962, 0.0), CONFIG)

    assert verdict is Verdict.ACCEPTED
    assert state.accepted == Reading(178962, 0.0)
    assert state.held is None


def test_unchanged_counter_is_accepted():
    state, verdicts = _feed([Reading(100, 0.0), Reading(100, 15.0)])

    assert verdicts == [Verdict.ACCEPTED, Verdict.ACCEPTED]
    assert state.accepted == Reading(100, 15.0)


def test_the_real_2026_12_10_sequence_is_accepted():
    # 178960 at 14:18:53, then 178962 at 14:21:08 (135 s later).
    _, verdicts = _feed([Reading(178960, 0.0), Reading(178962, 135.0)])

    assert verdicts == [Verdict.ACCEPTED, Verdict.ACCEPTED]


def test_increase_at_the_rated_flow_limit_is_accepted():
    # 1 hour at 400 ft³/h = 40 counts, plus 1 for quantization.
    _, verdicts = _feed([Reading(100, 0.0), Reading(141, 3600.0)])

    assert verdicts[-1] is Verdict.ACCEPTED


def test_increase_at_the_rated_flow_is_accepted():
    # 400 ft³ in an hour, +1 for quantization: the largest plausible step.
    _, verdicts = _feed([Reading(100, 0.0), Reading(501, 3600.0)])

    assert verdicts[-1] is Verdict.ACCEPTED


def test_increase_beyond_the_rated_flow_is_held():
    state, verdicts = _feed([Reading(100, 0.0), Reading(502, 3600.0)])

    assert verdicts[-1] is Verdict.HELD
    assert state.accepted == Reading(100, 0.0)
    assert state.held == Reading(502, 3600.0)


def test_a_decrease_is_held():
    state, verdicts = _feed([Reading(100, 0.0), Reading(99, 15.0)])

    assert verdicts[-1] is Verdict.HELD
    assert state.accepted == Reading(100, 0.0)


def test_an_isolated_glitch_never_lands():
    # A corrupt jump, then normal readings continue from the real value.
    state, verdicts = _feed([Reading(100, 0.0), Reading(900_000, 15.0), Reading(100, 30.0)])

    assert verdicts == [Verdict.ACCEPTED, Verdict.HELD, Verdict.ACCEPTED]
    assert state.accepted == Reading(100, 30.0)
    assert state.held is None


def test_a_confirmed_reset_lands_one_reading_late():
    # The utility swaps the module: the counter restarts near zero.
    state, verdicts = _feed([Reading(178962, 0.0), Reading(3, 15.0), Reading(3, 30.0)])

    assert verdicts == [Verdict.ACCEPTED, Verdict.HELD, Verdict.ACCEPTED]
    assert state.accepted == Reading(3, 30.0)
    assert state.held is None


def test_two_different_glitches_in_a_row_do_not_confirm_each_other():
    state, verdicts = _feed([Reading(100, 0.0), Reading(500_000, 15.0), Reading(7, 30.0)])

    assert verdicts == [Verdict.ACCEPTED, Verdict.HELD, Verdict.HELD]
    assert state.accepted == Reading(100, 0.0)
    assert state.held == Reading(7, 30.0)


def test_a_long_gap_allows_a_proportionally_larger_increase():
    # Collector down for 10 hours with the furnace running: up to 4001 counts.
    _, verdicts = _feed([Reading(100, 0.0), Reading(3_500, 36_000.0)])

    assert verdicts[-1] is Verdict.ACCEPTED


def test_is_plausible_successor_treats_clock_going_backwards_as_zero_elapsed():
    previous = Reading(100, 1000.0)

    assert is_plausible_successor(previous, Reading(101, 900.0), CONFIG)
    assert not is_plausible_successor(previous, Reading(102, 900.0), CONFIG)
