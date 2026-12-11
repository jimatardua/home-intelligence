from __future__ import annotations

import pytest

from site_shared.values import float_or_none


@pytest.mark.parametrize(
    "value, expected",
    [("21.5", 21.5), ("-3", -3.0), (7, 7.0), (2.5, 2.5), (" 4 ", 4.0)],
)
def test_numbers_and_numeric_strings_convert(value, expected):
    assert float_or_none(value) == expected


@pytest.mark.parametrize(
    "value", [None, "unknown", "unavailable", "", "abc", [1], {"a": 1}, True, False]
)
def test_non_numbers_become_none(value):
    assert float_or_none(value) is None
