"""Tests for blinds.py: one command per blind, two repeats, newest press wins.

HA is always mocked: nothing here can move a real blind."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from control_panel import blinds, ha_client
from control_panel.const import OFFICE_COVERS, REPEAT_AFTER_SECONDS, ROUNDS, SECONDS_BETWEEN_BLINDS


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


@pytest.mark.parametrize("position, service", [(100, "open_cover"), (0, "close_cover")])
def test_open_and_close_repeat_room_wide_then_blind_by_blind(ha, timers, position, service):
    blinds.move_room("office", position)
    assert len(timers) == 1  # round 3 is scheduled only once round 2 has gone out
    timers[0].fire()
    assert sent(ha) == [*OFFICE_COVERS, OFFICE_COVERS]
    timers[1].fire()
    assert sent(ha) == [*OFFICE_COVERS, OFFICE_COVERS, *OFFICE_COVERS]
    assert {c.args[1] for c in ha.call_args_list} == {service}


def test_mid_repeats_blind_by_blind_both_times(ha, timers):
    blinds.move_room("office", 50)
    timers[0].fire()
    timers[1].fire()
    assert sent(ha) == OFFICE_COVERS * 3
    assert all(c.kwargs == {"position": 50} for c in ha.call_args_list)


@pytest.mark.parametrize("position", [0, 50, 100])
def test_stops_after_the_last_round_and_always_waits_for_the_blinds_to_stop(ha, timers, position):
    blinds.move_room("office", position)
    for timer in timers:  # grows as each round schedules the next
        assert len(timers) < 10
        timer.fire()
    assert [(t.seconds, t.started, t.daemon) for t in timers] == [(REPEAT_AFTER_SECONDS, True, True)] * (ROUNDS - 1)


@pytest.mark.parametrize("position", [0, 50])
def test_newer_press_cancels_the_third_round_too(ha, timers, position):
    blinds.move_room("office", position)
    timers[0].fire()
    blinds.move_room("office", 100)
    ha.reset_mock()
    made = len(timers)
    timers[1].fire()
    ha.assert_not_called()
    assert len(timers) == made


@pytest.mark.parametrize("position", [0, 50])
def test_a_cancelled_second_round_schedules_no_third(ha, timers, position):
    blinds.move_room("office", position)
    blinds.move_room("office", 100)
    made = len(timers)
    timers[0].fire()
    assert len(timers) == made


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


def test_the_third_round_still_goes_out_when_the_second_failed(ha, timers):
    blinds.move_room("office", 100)
    ha.side_effect = ha_client.HomeAssistantUnreachable("refused")
    timers[0].fire()
    ha.reset_mock(side_effect=True)
    timers[1].fire()
    assert sent(ha) == OFFICE_COVERS
