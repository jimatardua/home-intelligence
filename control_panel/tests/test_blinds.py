"""Tests for blinds.py: one command per blind, one repeat, newest press wins.

HA is always mocked: nothing here can move a real blind."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from control_panel import blinds, ha_client
from control_panel.const import OFFICE_COVERS, REPEAT_AFTER_SECONDS, SECONDS_BETWEEN_BLINDS


@pytest.fixture
def ha():
    with patch.object(ha_client, "call_service") as mock_call:
        yield mock_call


@pytest.fixture
def timers():
    """Captures each repeat instead of waiting for it; run one with .fire()."""
    made = []

    class FakeTimer:
        def __init__(self, seconds, function, args):
            self.seconds, self.fire, self.started = seconds, lambda: function(*args), False
            made.append(self)

        def start(self):
            self.started = True

    with patch.object(blinds.threading, "Timer", FakeTimer):
        yield made


@pytest.fixture(autouse=True)
def sleeps():
    with patch.object(blinds.time, "sleep") as mock_sleep:
        yield mock_sleep


def sent(ha):
    return [c.args[2] for c in ha.call_args_list]


def test_each_blind_gets_its_own_command_never_a_list(ha, timers):
    blinds.move_room("office", 100)
    assert sent(ha) == OFFICE_COVERS
    assert all(isinstance(entity, str) for entity in sent(ha))


def test_pauses_between_blinds_but_not_before_the_first(ha, timers, sleeps):
    ha.side_effect = lambda *a, **k: sleeps.assert_not_called() if len(ha.call_args_list) == 1 else None
    blinds.move_room("office", 100)
    assert [c.args for c in sleeps.call_args_list] == [(SECONDS_BETWEEN_BLINDS,)] * 3


def test_a_whole_room_finishes_inside_the_stream_decks_timeout():
    assert (len(OFFICE_COVERS) - 1) * SECONDS_BETWEEN_BLINDS + len(OFFICE_COVERS) * 1 < 15


def test_repeats_once_after_the_blinds_have_stopped(ha, timers):
    blinds.move_room("office", 0)
    assert [(t.seconds, t.started, t.daemon) for t in timers] == [(REPEAT_AFTER_SECONDS, True, True)]
    timers[0].fire()
    assert sent(ha) == [*OFFICE_COVERS, OFFICE_COVERS]  # the second round is one room-wide call
    assert len(timers) == 1  # a repeat does not schedule another


def test_mid_repeats_blind_by_blind(ha, timers):
    blinds.move_room("office", 50)
    timers[0].fire()
    assert sent(ha) == OFFICE_COVERS * 2


def test_repeat_waits_longer_than_the_integrations_travel_time():
    assert REPEAT_AFTER_SECONDS > 20


def test_newer_press_cancels_the_older_repeat(ha, timers):
    blinds.move_room("office", 100)
    blinds.move_room("office", 0)
    ha.reset_mock()
    timers[0].fire()
    ha.assert_not_called()


def test_a_press_in_another_room_does_not_cancel_the_repeat(ha, timers):
    blinds.move_room("office", 100)
    blinds.move_room("dining", 0)
    ha.reset_mock()
    timers[0].fire()
    assert sent(ha) == [OFFICE_COVERS]


def test_newer_press_takes_over_between_blinds(ha, timers):
    def newer_press_after_first(*args, **kwargs):
        blinds._presses["office"] += 1

    ha.side_effect = newer_press_after_first
    blinds.move_room("office", 100)
    assert sent(ha) == OFFICE_COVERS[:1]
    assert timers == []


def test_one_blind_failing_still_tries_the_rest_then_reports_it(ha, timers):
    ha.side_effect = [ha_client.HomeAssistantError("hub timeout"), None, None, None]
    with pytest.raises(ha_client.HomeAssistantError, match="hub timeout"):
        blinds.move_room("office", 100)
    assert sent(ha) == OFFICE_COVERS
    assert len(timers) == 1


def test_ha_unreachable_stops_at_once_and_does_not_repeat(ha, timers):
    ha.side_effect = ha_client.HomeAssistantUnreachable("refused")
    with pytest.raises(ha_client.HomeAssistantUnreachable):
        blinds.move_room("office", 100)
    assert len(sent(ha)) == 1
    assert timers == []


def test_a_failing_repeat_is_logged_not_raised(ha, timers, caplog):
    blinds.move_room("office", 100)
    ha.side_effect = ha_client.HomeAssistantUnreachable("refused")
    timers[0].fire()
    assert "repeat of office" in caplog.text
