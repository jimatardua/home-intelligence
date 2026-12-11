"""Converting Home Assistant state strings and attributes to numbers.

HA stores every state as a string, and a sensor that isn't reporting has the
state "unknown" or "unavailable" rather than a number. Attributes can be any
JSON type. The pages show a gap for anything that isn't a number, so they
all need the same forgiving conversion; this is its one copy.
"""

from __future__ import annotations


def float_or_none(value: object) -> float | None:
    """`value` as a float, or None if it is missing or not numeric.

    Booleans are not numbers here: a JSON `true` attribute is not 1.0 of
    anything.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
