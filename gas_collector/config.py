"""Meter configuration and unit conversion for the gas-meter collector.

Every number that ties the radio module's counter to real gas volume lives
here, in one place, because HA's long-term statistics for a
`total_increasing` sensor record a permanent step if any of them changes
after data starts flowing. Change them only together with a fresh dial
check (see docs/gas-meter.md, "Calibration").

Values measured 2026-12-10 (docs/gas-meter.md):
- The ERT on the gas meter is ID 95768604 and broadcasts SCM+.
- One ERT count is 10 ft³: dials read ~2,789,6xx ft³ while the ERT sent
  178962, and 178962 × 10 = 1,789,620 -- the lower digits line up.
- The millions digit differs by one, so the ERT counter sits 1,000,000 ft³
  below the dials. The offset is applied so the published total matches
  the dials (and so Enbridge's bills).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

FT3_PER_CCF = 100

DEFAULT_METER_ID = 95768604
DEFAULT_FT3_PER_COUNT = 10
DEFAULT_DIAL_OFFSET_FT3 = 1_000_000

# Rated maximum flow of the Schlumberger 400A diaphragm meter (the "400"),
# in ft³/hour. Nothing in the house can push more gas than the meter can
# pass, so a reading implying more than this is a corrupt packet or a reset,
# not real usage -- see validate.py.
DEFAULT_MAX_FLOW_FT3_PER_HOUR = 400.0


@dataclass(frozen=True)
class MeterConfig:
    meter_id: int = DEFAULT_METER_ID
    ft3_per_count: int = DEFAULT_FT3_PER_COUNT
    dial_offset_ft3: int = DEFAULT_DIAL_OFFSET_FT3
    max_flow_ft3_per_hour: float = DEFAULT_MAX_FLOW_FT3_PER_HOUR

    def __post_init__(self) -> None:
        if self.meter_id <= 0:
            raise ValueError(f"meter_id must be positive, got {self.meter_id}")
        if self.ft3_per_count <= 0:
            raise ValueError(f"ft3_per_count must be positive, got {self.ft3_per_count}")
        if self.dial_offset_ft3 < 0:
            raise ValueError(f"dial_offset_ft3 must not be negative, got {self.dial_offset_ft3}")
        if self.max_flow_ft3_per_hour <= 0:
            raise ValueError(f"max_flow_ft3_per_hour must be positive, got {self.max_flow_ft3_per_hour}")

    def total_ft3(self, consumption_count: int) -> int:
        """The meter's dial reading, in ft³, for one ERT counter value."""
        return consumption_count * self.ft3_per_count + self.dial_offset_ft3

    def total_ccf(self, consumption_count: int) -> float:
        """The same reading in CCF (hundreds of ft³), the unit Enbridge bills in."""
        return round(self.total_ft3(consumption_count) / FT3_PER_CCF, 2)

    def max_plausible_increase(self, elapsed_seconds: float) -> int:
        """Largest counter increase physically possible in `elapsed_seconds`.

        The +1 absorbs quantization: a counter that was one cubic foot short
        of ticking can tick immediately, so even zero elapsed time allows one
        count. A negative elapsed time (clock step) is treated as zero.
        """
        elapsed_hours = max(elapsed_seconds, 0.0) / 3600
        return math.floor(self.max_flow_ft3_per_hour * elapsed_hours / self.ft3_per_count) + 1


def _int_from_env(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer, got {raw!r}") from exc


def config_from_env(env: Mapping[str, str]) -> MeterConfig:
    """Builds the config from environment variables, falling back to the
    measured defaults above. An unparseable value raises rather than
    silently using the default -- a typo in the unit file should stop the
    service, not publish wrong numbers."""
    return MeterConfig(
        meter_id=_int_from_env(env, "GAS_METER_ID", DEFAULT_METER_ID),
        ft3_per_count=_int_from_env(env, "GAS_FT3_PER_COUNT", DEFAULT_FT3_PER_COUNT),
        dial_offset_ft3=_int_from_env(env, "GAS_DIAL_OFFSET_FT3", DEFAULT_DIAL_OFFSET_FT3),
    )
