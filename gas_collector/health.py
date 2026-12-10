"""Stall watchdog bookkeeping for the radio pipeline, as pure transitions.

The radio pipeline (rtl_tcp feeding rtlamr) can fail in two ways:

- **Loudly:** a child process exits. Restart after a short cooldown.
- **Silently:** both processes keep running but no reading arrives. The
  2026-12-10 test showed rtl_tcp can stop responding to SIGTERM, and a
  USB dongle can wedge with every process still alive. Restart once the
  silence passes STALE_AFTER_SECONDS.

A restart attempt counts as a failure until a reading proves the pipeline
works again -- the lesson govee_collector learned on 2026-09-09, when a
"successful" restart that delivered nothing kept health at "ok" for 13
hours. After STUCK_AFTER_CONSECUTIVE_FAILURES the status becomes "stuck":
the dongle most likely needs unplugging, which the collector can't do.

Deliberately mirrors govee_collector/collector.py's WatchdogState. The two
should be merged into one shared module (tasks/backlog.md) once this
collector has run live; doing it now would mean changing the live govee
service in the same change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace

# The ERT was heard every 15 s to 2 min on 2026-12-10, including when the
# counter wasn't changing. Ten minutes of silence is therefore well outside
# normal behaviour, while leaving room for a few missed transmissions.
STALE_AFTER_SECONDS = 600.0

# After a restart, give the pipeline the same window to produce a reading
# before trying again -- restarting faster than the meter transmits would
# count perfectly healthy restarts as failures.
STALE_RESTART_RETRY_SECONDS = STALE_AFTER_SECONDS

# A child process that exited is restarted after this cooldown, so a
# crash loop (dongle unplugged, binary missing) can't spin the CPU.
EXITED_RESTART_COOLDOWN_SECONDS = 30.0

STUCK_AFTER_CONSECUTIVE_FAILURES = 3

HEALTH_STATUS_OK = "ok"
HEALTH_STATUS_STALE = "stale"
HEALTH_STATUS_STUCK = "stuck"


@dataclass(frozen=True)
class WatchdogState:
    last_reading_at: float
    last_restart_attempt_at: float = 0.0
    consecutive_restart_failures: int = 0


def after_reading(watchdog: WatchdogState, now: float) -> WatchdogState:
    """Any reading from our meter -- accepted or held by validate.py -- proves
    the radio pipeline works, so the staleness clock and failure count reset."""
    return replace(watchdog, last_reading_at=now, consecutive_restart_failures=0)


def after_restart_attempt(watchdog: WatchdogState, now: float) -> WatchdogState:
    """Counted as a failure until a reading proves otherwise; never advances
    last_reading_at (see the module docstring)."""
    return replace(
        watchdog,
        last_restart_attempt_at=now,
        consecutive_restart_failures=watchdog.consecutive_restart_failures + 1,
    )


def is_stale(watchdog: WatchdogState, now: float) -> bool:
    return (now - watchdog.last_reading_at) > STALE_AFTER_SECONDS


def should_restart(watchdog: WatchdogState, pipeline_running: bool, now: float) -> bool:
    since_last_attempt = now - watchdog.last_restart_attempt_at
    if not pipeline_running:
        return since_last_attempt > EXITED_RESTART_COOLDOWN_SECONDS
    return is_stale(watchdog, now) and since_last_attempt > STALE_RESTART_RETRY_SECONDS


def compute_health_status(watchdog: WatchdogState, now: float) -> str:
    if not is_stale(watchdog, now):
        return HEALTH_STATUS_OK
    if watchdog.consecutive_restart_failures >= STUCK_AFTER_CONSECUTIVE_FAILURES:
        return HEALTH_STATUS_STUCK
    return HEALTH_STATUS_STALE


def build_health_payload(watchdog: WatchdogState, now: float) -> str:
    return json.dumps(
        {
            "status": compute_health_status(watchdog, now),
            "seconds_since_last_reading": round(now - watchdog.last_reading_at),
            "consecutive_restart_failures": watchdog.consecutive_restart_failures,
        }
    )
