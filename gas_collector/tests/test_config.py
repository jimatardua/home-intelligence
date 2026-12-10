from __future__ import annotations

import pytest

from gas_collector.config import (
    DEFAULT_DIAL_OFFSET_FT3,
    DEFAULT_FT3_PER_COUNT,
    DEFAULT_METER_ID,
    MeterConfig,
    config_from_env,
)


def test_defaults_match_the_2026_12_10_measurements():
    config = MeterConfig()

    assert config.meter_id == 95768604
    assert config.ft3_per_count == 10
    assert config.dial_offset_ft3 == 1_000_000


def test_total_reproduces_the_photographed_dials():
    # 2026-12-10 ~14:44: dials ~2,789,6xx ft³, ERT count 178962.
    config = MeterConfig()

    assert config.total_ft3(178962) == 2_789_620
    assert config.total_ccf(178962) == pytest.approx(27896.2)


def test_total_ccf_rounds_to_two_decimals():
    config = MeterConfig(ft3_per_count=1, dial_offset_ft3=0)

    assert config.total_ccf(12345) == 123.45
    assert config.total_ccf(1) == 0.01


def test_max_plausible_increase_allows_one_count_at_zero_elapsed():
    assert MeterConfig().max_plausible_increase(0) == 1


def test_max_plausible_increase_treats_negative_elapsed_as_zero():
    assert MeterConfig().max_plausible_increase(-500) == 1


def test_max_plausible_increase_scales_with_rated_flow():
    # 400 ft³/h at 10 ft³/count = 40 counts/hour, +1 for quantization.
    config = MeterConfig()

    assert config.max_plausible_increase(3600) == 41
    assert config.max_plausible_increase(90) == 2  # 1 count in 90 s, +1


@pytest.mark.parametrize(
    "field, value",
    [
        ("meter_id", 0),
        ("ft3_per_count", 0),
        ("dial_offset_ft3", -1),
        ("max_flow_ft3_per_hour", 0),
    ],
)
def test_invalid_config_is_rejected(field, value):
    with pytest.raises(ValueError):
        MeterConfig(**{field: value})


def test_config_from_env_uses_defaults_when_unset_or_blank():
    config = config_from_env({"GAS_METER_ID": "  "})

    assert config.meter_id == DEFAULT_METER_ID
    assert config.ft3_per_count == DEFAULT_FT3_PER_COUNT
    assert config.dial_offset_ft3 == DEFAULT_DIAL_OFFSET_FT3


def test_config_from_env_reads_overrides():
    config = config_from_env(
        {"GAS_METER_ID": "123", "GAS_FT3_PER_COUNT": "1", "GAS_DIAL_OFFSET_FT3": "0"}
    )

    assert config == MeterConfig(meter_id=123, ft3_per_count=1, dial_offset_ft3=0)


def test_config_from_env_rejects_a_typo_instead_of_falling_back():
    with pytest.raises(ValueError, match="GAS_FT3_PER_COUNT"):
        config_from_env({"GAS_FT3_PER_COUNT": "10x"})
