"""Parses rtlamr's JSON output into readings for our meter only.

rtlamr is run with `-filterid` set to our meter, so in normal operation
every line is ours. This module checks again anyway, because the radio
hears every meter in range. **Other meters' IDs and readings are never
logged, returned or published** -- they are a neighbour's household data.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

# rtlamr message type -> (key holding the meter ID, key holding the counter).
# SCM+ is what this ERT was observed sending (2026-12-10). Plain SCM is
# accepted too so a change of `-msgtype` doesn't silently drop every reading.
_ID_AND_CONSUMPTION_KEYS: dict[str, tuple[str, str]] = {
    "SCM+": ("EndpointID", "Consumption"),
    "SCM": ("ID", "Consumption"),
}


@dataclass(frozen=True)
class Reading:
    consumption_count: int
    received_at: float  # time.time() when the line was read


def parse_rtlamr_line(line: str, meter_id: int, received_at: float) -> Reading | None:
    """One line of `rtlamr -format=json` output -> a Reading, or None.

    None covers every reason a line isn't a usable reading for our meter:
    blank, not JSON, an unknown message type, someone else's meter, or a
    missing / malformed counter. The caller doesn't need to tell these apart.
    """
    line = line.strip()
    if not line:
        return None
    try:
        decoded = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(decoded, dict):
        return None

    message_type = decoded.get("Type")
    message = decoded.get("Message")
    if not isinstance(message_type, str) or not isinstance(message, dict):
        return None
    keys = _ID_AND_CONSUMPTION_KEYS.get(message_type)
    if keys is None:
        return None

    id_key, consumption_key = keys
    if message.get(id_key) != meter_id:
        return None

    consumption = message.get(consumption_key)
    # bool is a subclass of int; a JSON true/false is never a valid counter.
    if not isinstance(consumption, int) or isinstance(consumption, bool) or consumption < 0:
        return None

    return Reading(consumption_count=consumption, received_at=received_at)
