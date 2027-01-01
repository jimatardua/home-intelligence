"""Moves a room's blinds one at a time, then repeats the commands once.

The blinds are one-way radio: nothing ever reports back that a blind heard
its command, and some miss one now and then. Two things found live on
2027-01-01 shape this module:

- Office 4 ignored the hub's room-wide command three times in a row, then
  obeyed the first command addressed to it alone. Calling HA once with all
  of a room's covers makes the neosmartblinds integration merge open/close
  into that room-wide command, so each cover gets its own call instead,
  one after the other (calls that overlap would be merged again).
- A second, identical command catches a blind that missed the first and
  does nothing to one that is already there. It has to wait until HA thinks
  the blinds have stopped (REPEAT_AFTER_SECONDS): a command sent while a
  cover is "moving" makes the integration send STOP first.
"""

from __future__ import annotations

import logging
import threading

from control_panel import ha_client
from control_panel.const import COVER_MID_POSITION, COVER_POSITION_SERVICE, REPEAT_AFTER_SECONDS, ROOM_COVERS

_LOGGER = logging.getLogger(__name__)

# One lock per room, held for one blind's command at a time, and a count of
# the presses so far. A newer press takes over from an older one between
# blinds, and cancels its repeat.
_locks = {room: threading.Lock() for room in ROOM_COVERS}
_presses = {room: 0 for room in ROOM_COVERS}


def _send(entity_id: str, position: int) -> None:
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
    for entity_id in ROOM_COVERS[room]:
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


def _repeat(room: str, position: int, press: int) -> None:
    try:
        _send_to_each(room, position, press)
    except (ha_client.HomeAssistantUnreachable, ha_client.HomeAssistantError) as err:
        _LOGGER.warning("repeat of %s to %s failed: %s", room, position, err)


def move_room(room: str, position: int) -> None:
    with _locks[room]:
        _presses[room] += 1
        press = _presses[room]
    try:
        current = _send_to_each(room, position, press)
    except ha_client.HomeAssistantError:
        _schedule_repeat(room, position, press)  # the blind that failed gets its second chance too
        raise
    if current:
        _schedule_repeat(room, position, press)


def _schedule_repeat(room: str, position: int, press: int) -> None:
    timer = threading.Timer(REPEAT_AFTER_SECONDS, _repeat, args=(room, position, press))
    timer.daemon = True
    timer.start()
