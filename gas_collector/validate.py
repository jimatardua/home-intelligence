"""Plausibility filter between the radio and Home Assistant.

rtlamr already drops packets that fail their CRC, but a statistics sensor
in HA is unforgiving: one bad value permanently distorts long-term history
(a spike up, or a drop that HA reads as a meter reset). So a reading is
published only if it is physically possible given the last accepted one:

- the counter never goes backwards, and
- it can't rise faster than the meter's rated maximum flow
  (MeterConfig.max_plausible_increase).

A reading that fails either check is held back, not dropped outright, and
is accepted only if the very next reading agrees with it. This is the same
confirm-before-accept approach govee_collector uses for battery jumps: a
real discontinuity (the utility swaps the module, or the counter resets)
lands one reading late, and an isolated bad packet never lands at all.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from gas_collector.config import MeterConfig
from gas_collector.parse import Reading


class Verdict(Enum):
    ACCEPTED = "accepted"
    HELD = "held"  # implausible; waiting for the next reading to confirm it


@dataclass(frozen=True)
class ValidatorState:
    accepted: Reading | None = None
    held: Reading | None = None


def is_plausible_successor(previous: Reading, current: Reading, config: MeterConfig) -> bool:
    increase = current.consumption_count - previous.consumption_count
    if increase < 0:
        return False
    elapsed = current.received_at - previous.received_at
    return increase <= config.max_plausible_increase(elapsed)


def apply_reading(state: ValidatorState, reading: Reading, config: MeterConfig) -> tuple[ValidatorState, Verdict]:
    """Pure state transition: returns the new state and what happened to `reading`.

    - The first reading ever is accepted (there is nothing to compare with;
      rtlamr's CRC is the only guard, the same as for every later reading).
    - A plausible successor of the last accepted reading is accepted, and
      any held reading is discarded as the glitch it evidently was.
    - Otherwise, if it is a plausible successor of the held reading, the
      two agree: the discontinuity is real, and the reading is accepted.
    - Otherwise it becomes the new held reading.
    """
    if state.accepted is None:
        return ValidatorState(accepted=reading), Verdict.ACCEPTED

    if is_plausible_successor(state.accepted, reading, config):
        return ValidatorState(accepted=reading), Verdict.ACCEPTED

    if state.held is not None and is_plausible_successor(state.held, reading, config):
        return ValidatorState(accepted=reading), Verdict.ACCEPTED

    return ValidatorState(accepted=state.accepted, held=reading), Verdict.HELD
