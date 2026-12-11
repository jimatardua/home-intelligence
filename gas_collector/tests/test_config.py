from __future__ import annotations

import pytest

from gas_collector.config import (
    DEFAULT_FT3_PER_COUNT,
    DEFAULT_METER_ID,
    MeterConfig,
    config_from_env,
)


def test_defaults_match_the_2026_12_11_calibration():
    config = MeterConfig()

    assert config.meter_id == 95768604
    assert config.ft3_per_count == 1


def test_total_is_the_billing_register():
    # Enbridge's 12/09/2026 bill read 1782 CCF; the ERT sent 178962 the next
    # afternoon after ~7 CCF more use. Total in CCF = count / 100, no offset.
    config = MeterConfig()

    assert config.total_ft3(178962) == 178_962
    assert config.total_ccf(178962) == pytest.approx(1789.62)


def test_overnight_usage_matches_the_bill_rate():
    # 178962 (2026-12-10 ~14:45) to 179344 (2026-12-11 ~08:14), ~17.5 h.
    # The bill averaged 137 CCF / 26 days = 5.27 CCF/day.
    config = MeterConfig()
    ccf_per_day = (config.total_ccf(179344) - config.total_ccf(178962)) / 17.5 * 24

    assert 4.0 < ccf_per_day < 7.0


def test_total_ccf_rounds_to_two_decimals():
    config = MeterConfig(ft3_per_count=1)

    assert config.total_ccf(12345) == 123.45
    assert config.total_ccf(1) == 0.01


def test_max_plausible_increase_allows_one_count_at_zero_elapsed():
    assert MeterConfig().max_plausible_increase(0) == 1


def test_max_plausible_increase_treats_negative_elapsed_as_zero():
    assert MeterConfig().max_plausible_increase(-500) == 1


def test_max_plausible_increase_scales_with_rated_flow():
    # 400 ft³/h at 1 ft³/count = 400 counts/hour, +1 for quantization.
    config = MeterConfig()

    assert config.max_plausible_increase(3600) == 401
    assert config.max_plausible_increase(90) == 11  # 10 counts in 90 s, +1


def test_max_plausible_increase_scales_with_ft3_per_count():
    assert MeterConfig(ft3_per_count=10).max_plausible_increase(3600) == 41


@pytest.mark.parametrize(
    "field, value",
    [
        ("meter_id", 0),
        ("ft3_per_count", 0),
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


def test_config_from_env_reads_overrides():
    config = config_from_env(
        {"GAS_METER_ID": "123", "GAS_FT3_PER_COUNT": "10"}
    )

    assert config == MeterConfig(meter_id=123, ft3_per_count=10)


def test_config_from_env_rejects_a_typo_instead_of_falling_back():
    with pytest.raises(ValueError, match="GAS_FT3_PER_COUNT"):
        config_from_env({"GAS_FT3_PER_COUNT": "10x"})
