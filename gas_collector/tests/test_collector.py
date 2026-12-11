from __future__ import annotations

import json

from gas_collector.collector import (
    STATE_HEARTBEAT_SECONDS,
    CollectorState,
    build_state_payload,
    process_lines,
)
from gas_collector.config import MeterConfig
from gas_collector.health import WatchdogState
from gas_collector.validate import ValidatorState

CONFIG = MeterConfig()
START = 10_000.0


def _line(consumption: int, endpoint_id: int = 95768604) -> str:
    return json.dumps({"Type": "SCM+", "Message": {"EndpointID": endpoint_id, "Consumption": consumption}})


def _fresh_state() -> CollectorState:
    return CollectorState(validator=ValidatorState(), watchdog=WatchdogState(last_reading_at=START))


def test_state_payload_is_the_billing_register():
    assert json.loads(build_state_payload(178962, CONFIG)) == {
        "total_ccf": 1789.62,
        "total_ft3": 178_962,
        "consumption_count": 178962,
    }


def test_nothing_published_before_the_first_reading():
    state, payload = process_lines(_fresh_state(), [], START + 15, CONFIG)

    assert payload is None
    assert state.last_published_count is None


def test_first_reading_is_published_and_feeds_the_watchdog():
    state, payload = process_lines(_fresh_state(), [_line(178962)], START + 15, CONFIG)

    assert json.loads(payload)["consumption_count"] == 178962
    assert state.watchdog.last_reading_at == START + 15
    assert state.last_published_count == 178962


def test_unchanged_counter_is_not_republished_until_the_heartbeat():
    state, _ = process_lines(_fresh_state(), [_line(100)], START, CONFIG)

    state, payload = process_lines(state, [_line(100)], START + 60, CONFIG)
    assert payload is None

    state, payload = process_lines(state, [], START + STATE_HEARTBEAT_SECONDS, CONFIG)
    assert json.loads(payload)["consumption_count"] == 100


def test_a_change_is_published_immediately():
    state, _ = process_lines(_fresh_state(), [_line(100)], START, CONFIG)

    _, payload = process_lines(state, [_line(101)], START + 15, CONFIG)

    assert json.loads(payload)["consumption_count"] == 101


def test_a_held_glitch_is_not_published_but_proves_the_radio_works():
    state, _ = process_lines(_fresh_state(), [_line(100)], START, CONFIG)

    state, payload = process_lines(state, [_line(999_999)], START + 15, CONFIG)

    assert payload is None
    assert state.last_published_count == 100
    assert state.watchdog.last_reading_at == START + 15


def test_neighbours_and_junk_neither_publish_nor_feed_the_watchdog():
    state, payload = process_lines(
        _fresh_state(), [_line(5, endpoint_id=11111111), "garbage", ""], START + 15, CONFIG
    )

    assert payload is None
    assert state.watchdog.last_reading_at == START


def test_batch_publishes_only_the_latest_accepted_value():
    _, payload = process_lines(_fresh_state(), [_line(100), _line(100), _line(101)], START, CONFIG)

    assert json.loads(payload)["consumption_count"] == 101
