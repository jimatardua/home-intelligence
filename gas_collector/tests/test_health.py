from __future__ import annotations

import json

from gas_collector.health import (
    EXITED_RESTART_COOLDOWN_SECONDS,
    HEALTH_STATUS_OK,
    HEALTH_STATUS_STALE,
    HEALTH_STATUS_STUCK,
    STALE_AFTER_SECONDS,
    STUCK_AFTER_CONSECUTIVE_FAILURES,
    WatchdogState,
    after_reading,
    after_restart_attempt,
    build_health_payload,
    compute_health_status,
    is_stale,
    should_restart,
)

START = 10_000.0


def test_fresh_watchdog_is_ok():
    watchdog = WatchdogState(last_reading_at=START)

    assert compute_health_status(watchdog, START + 1) == HEALTH_STATUS_OK
    assert not should_restart(watchdog, pipeline_running=True, now=START + 1)


def test_becomes_stale_after_the_threshold():
    watchdog = WatchdogState(last_reading_at=START)

    assert not is_stale(watchdog, START + STALE_AFTER_SECONDS)
    assert is_stale(watchdog, START + STALE_AFTER_SECONDS + 1)
    assert compute_health_status(watchdog, START + STALE_AFTER_SECONDS + 1) == HEALTH_STATUS_STALE


def test_running_but_silent_pipeline_is_restarted_once_stale():
    watchdog = WatchdogState(last_reading_at=START)

    assert should_restart(watchdog, pipeline_running=True, now=START + STALE_AFTER_SECONDS + 1)


def test_stale_restart_waits_a_full_window_before_retrying():
    now = START + STALE_AFTER_SECONDS + 1
    watchdog = after_restart_attempt(WatchdogState(last_reading_at=START), now)

    assert not should_restart(watchdog, pipeline_running=True, now=now + 60)
    assert should_restart(watchdog, pipeline_running=True, now=now + STALE_AFTER_SECONDS + 1)


def test_exited_pipeline_is_restarted_after_a_short_cooldown():
    watchdog = after_restart_attempt(WatchdogState(last_reading_at=START), START)

    assert not should_restart(watchdog, pipeline_running=False, now=START + 1)
    assert should_restart(watchdog, pipeline_running=False, now=START + EXITED_RESTART_COOLDOWN_SECONDS + 1)


def test_exited_pipeline_restarts_immediately_at_startup():
    # last_restart_attempt_at defaults to 0, i.e. long ago.
    assert should_restart(WatchdogState(last_reading_at=START), pipeline_running=False, now=START)


def test_restart_attempt_never_counts_as_a_reading():
    watchdog = after_restart_attempt(WatchdogState(last_reading_at=START), START + 700)

    assert watchdog.last_reading_at == START
    assert watchdog.consecutive_restart_failures == 1


def test_stuck_after_repeated_fruitless_restarts():
    watchdog = WatchdogState(last_reading_at=START)
    now = START + STALE_AFTER_SECONDS + 1
    for _ in range(STUCK_AFTER_CONSECUTIVE_FAILURES):
        watchdog = after_restart_attempt(watchdog, now)

    assert compute_health_status(watchdog, now) == HEALTH_STATUS_STUCK


def test_fast_crash_loop_is_ok_until_stale_then_immediately_stuck():
    # Crash-looping children rack up failures quickly, but health only
    # escalates once readings have actually been missing for the stale window.
    watchdog = WatchdogState(last_reading_at=START)
    for i in range(5):
        watchdog = after_restart_attempt(watchdog, START + i * 31)

    assert compute_health_status(watchdog, START + 200) == HEALTH_STATUS_OK
    assert compute_health_status(watchdog, START + STALE_AFTER_SECONDS + 1) == HEALTH_STATUS_STUCK


def test_a_reading_clears_failures_and_staleness():
    watchdog = WatchdogState(last_reading_at=START, consecutive_restart_failures=4)
    now = START + 5000

    recovered = after_reading(watchdog, now)

    assert recovered.consecutive_restart_failures == 0
    assert compute_health_status(recovered, now) == HEALTH_STATUS_OK


def test_health_payload_shape():
    watchdog = WatchdogState(last_reading_at=START, consecutive_restart_failures=2)

    payload = json.loads(build_health_payload(watchdog, START + 42.4))

    assert payload == {
        "status": HEALTH_STATUS_OK,
        "seconds_since_last_reading": 42,
        "consecutive_restart_failures": 2,
    }
