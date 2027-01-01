"""Moves a room's blinds one at a time, then sends the move twice more.

The blinds are one-way radio: nothing ever reports back that a blind heard
its command, and some miss one now and then. Two things found live on
2027-01-01 shape this module:

- Office 4 ignored the hub's room-wide command three times in a row, then
  obeyed the first command addressed to it alone. Calling HA once with all
  of a room's covers makes the neosmartblinds integration merge open/close
  into that room-wide command, so each cover gets its own call instead,
  one after the other (calls that overlap would be merged again).
- Office 1 and 3 ignored those calls until HA had the codes of their
  replaced motors (docs/control-panel.md); they heard only the room-wide
  command. The pause between blinds (SECONDS_BETWEEN_BLINDS) dates from
  before that was found. Whether the hub needs it is not known.
- The repeats catch a blind that missed the earlier rounds and do nothing
  to one that is already there. There are two (ROUNDS) because Office 3,
  with the hub right in front of it, ignored mid twice and obeyed the
  third, identical command. Each waits until HA thinks the blinds have
  stopped (REPEAT_AFTER_SECONDS): a command sent while a cover is "moving"
  makes the integration send STOP first.
"""

from __future__ import annotations

import logging
import threading
import time

from control_panel import ha_client
from control_panel.const import (
    COVER_MID_POSITION,
    COVER_POSITION_SERVICE,
    REPEAT_AFTER_SECONDS,
    ROOM_COVERS,
    ROUNDS,
    SECONDS_BETWEEN_BLINDS,
)

_LOGGER = logging.getLogger(__name__)

# One lock per room, held for one blind's command at a time, and a count of
# the presses so far. A newer press takes over from an older one between
# blinds, and cancels its repeats.
_locks = {room: threading.Lock() for room in ROOM_COVERS}
_presses = {room: 0 for room in ROOM_COVERS}


def _send(entity_id: str | list[str], position: int) -> None:
    if position == COVER_MID_POSITION:
        ha_client.call_service("cover", "set_cover_position", entity_id, position=position)
    else:
        ha_client.call_service("cover", COVER_POSITION_SERVICE[position], entity_id)


def _send_to_each(room: str, position: int, press: int) -> bool:
    """Commands every blind in the room; False if a newer press took over.

    One blind failing doesn't stop the others from being tried: the first
    error is raised at the end. HA being unreachable does stop it, since
    every other call would only wait for the same timeout.
    """
    first_error = None
    for i, entity_id in enumerate(ROOM_COVERS[room]):
        if i:
            time.sleep(SECONDS_BETWEEN_BLINDS)
        with _locks[room]:
            if _presses[room] != press:
                return False
            try:
                _send(entity_id, position)
            except ha_client.HomeAssistantError as err:
                _LOGGER.warning("%s: %s", entity_id, err)
                first_error = first_error or err
    if first_error is not None:
        raise first_error
    return True


def _send_to_room(room: str, position: int, press: int) -> bool:
    """One call for all covers, which the integration turns into the
    room-wide command; False if a newer press took over."""
    with _locks[room]:
        if _presses[room] != press:
            return False
        _send(ROOM_COVERS[room], position)
    return True


def _repeat(room: str, position: int, press: int, round_number: int) -> None:
    """Round 2 or later. Open and close go room-wide in round 2, in case a
    blind hears that better than its own command, and blind by blind after
    that. Mid has no room-wide form, so it always goes blind by blind."""
    room_wide = round_number == 2 and position != COVER_MID_POSITION
    try:
        current = (_send_to_room if room_wide else _send_to_each)(room, position, press)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        _LOGGER.warning("repeat of %s to %s failed: %s", room, position, err)
        current = True  # the next round is its next chance
    if current and round_number < ROUNDS:
        _schedule_repeat(room, position, press, round_number + 1)


def move_room(room: str, position: int) -> None:
    with _locks[room]:
        _presses[room] += 1
        press = _presses[room]
    try:
        current = _send_to_each(room, position, press)
    except ha_client.HomeAssistantError:
        _schedule_repeat(room, position, press, 2)  # the blind that failed gets its second chance too
        raise
    if current:
        _schedule_repeat(room, position, press, 2)


def _schedule_repeat(room: str, position: int, press: int, round_number: int) -> None:
    timer = threading.Timer(REPEAT_AFTER_SECONDS, _repeat, args=(room, position, press, round_number))
    timer.daemon = True
    timer.start()
