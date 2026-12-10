"""Gas meter collector: radio pipeline -> validation -> MQTT -> Home Assistant.

The decision logic is the pure `process_lines()`; `run()` only wires it to
the radio pipeline (radio.py) and the MQTT broker.

Requires MQTT_HOST, MQTT_USERNAME and MQTT_PASSWORD (the systemd unit
supplies these, the password from a non-repo env file -- see deploy.sh),
and optionally the GAS_* overrides in config.py.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import time
from dataclasses import dataclass, replace

import paho.mqtt.client as mqtt

from gas_collector.config import MeterConfig, config_from_env
from gas_collector.discovery import (
    HEALTH_TOPIC,
    STATE_TOPIC,
    STATUS_PAYLOAD_AVAILABLE,
    STATUS_PAYLOAD_NOT_AVAILABLE,
    STATUS_TOPIC,
    all_discovery_messages,
)
from gas_collector.health import (
    HEALTH_STATUS_OK,
    WatchdogState,
    after_reading,
    after_restart_attempt,
    build_health_payload,
    compute_health_status,
    should_restart,
)
from gas_collector.parse import parse_rtlamr_line
from gas_collector.radio import (
    RadioPipeline,
    RTL_TCP_PORT,
    RadioStartError,
    is_port_listening,
    read_proc_net_tcp,
    rtl_tcp_command,
    rtlamr_command,
)
from gas_collector.validate import ValidatorState, Verdict, apply_reading

LOGGER = logging.getLogger(__name__)

LOOP_INTERVAL_SECONDS = 15.0

# The state is re-published at least this often even when the counter
# hasn't moved, so HA's "last updated" keeps showing the meter is alive.
STATE_HEARTBEAT_SECONDS = 300.0

MQTT_PORT = 1883
MQTT_KEEPALIVE_SECONDS = 60
MQTT_CLIENT_ID = "gas-collector"
RTLAMR_BINARY = "/usr/local/bin/rtlamr"


@dataclass(frozen=True)
class CollectorState:
    validator: ValidatorState
    watchdog: WatchdogState
    last_published_count: int | None = None
    last_state_published_at: float = 0.0


def build_state_payload(consumption_count: int, config: MeterConfig) -> str:
    return json.dumps(
        {
            "total_ccf": config.total_ccf(consumption_count),
            "total_ft3": config.total_ft3(consumption_count),
            "consumption_count": consumption_count,
        }
    )


def process_lines(
    state: CollectorState, lines: list[str], now: float, config: MeterConfig
) -> tuple[CollectorState, str | None]:
    """Pure: folds a batch of rtlamr lines into the state, and returns the
    state payload to publish now, or None.

    Publishes when the accepted counter changes, and otherwise every
    STATE_HEARTBEAT_SECONDS once there is something to publish.
    """
    validator, watchdog = state.validator, state.watchdog
    for line in lines:
        reading = parse_rtlamr_line(line, config.meter_id, now)
        if reading is None:
            continue
        watchdog = after_reading(watchdog, now)
        validator, verdict = apply_reading(validator, reading, config)
        if verdict is Verdict.HELD:
            LOGGER.warning(
                "Holding back implausible reading %d (last accepted %s) until the next reading confirms it",
                reading.consumption_count,
                validator.accepted.consumption_count if validator.accepted else None,
            )

    state = replace(state, validator=validator, watchdog=watchdog)
    if validator.accepted is None:
        return state, None

    count = validator.accepted.consumption_count
    changed = count != state.last_published_count
    heartbeat_due = (now - state.last_state_published_at) >= STATE_HEARTBEAT_SECONDS
    if not (changed or heartbeat_due):
        return state, None

    state = replace(state, last_published_count=count, last_state_published_at=now)
    return state, build_state_payload(count, config)


class MqttPublisher:
    """Publishes retained QoS-1 messages to the broker, with discovery config
    and an "offline" last will set up on connect."""

    def __init__(self, config: MeterConfig) -> None:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=MQTT_CLIENT_ID)
        client.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])
        # If this process dies or the connection drops, the broker flips the
        # status topic to "offline", making every entity unavailable in HA.
        client.will_set(STATUS_TOPIC, payload=STATUS_PAYLOAD_NOT_AVAILABLE, qos=1, retain=True)

        def on_connect(client: mqtt.Client, userdata, flags, reason_code, properties) -> None:
            if reason_code != 0:
                LOGGER.error("MQTT connect failed: %s", reason_code)
                return
            LOGGER.info("Connected to MQTT broker -- publishing discovery config")
            for topic, payload in all_discovery_messages(config):
                client.publish(topic, json.dumps(payload), qos=1, retain=True)
            client.publish(STATUS_TOPIC, payload=STATUS_PAYLOAD_AVAILABLE, qos=1, retain=True)

        client.on_connect = on_connect
        client.connect(os.environ["MQTT_HOST"], MQTT_PORT, keepalive=MQTT_KEEPALIVE_SECONDS)
        client.loop_start()
        self._client = client

    def publish(self, topic: str, payload: str) -> None:
        self._client.publish(topic, payload, qos=1, retain=True)

    def close(self) -> None:
        self.publish(STATUS_TOPIC, STATUS_PAYLOAD_NOT_AVAILABLE)
        self._client.loop_stop()
        self._client.disconnect()


class LogPublisher:
    """Dry-run stand-in for MqttPublisher: logs what would be published and
    sends nothing. Used to test the radio and calibration without touching
    Home Assistant (whose statistics keep the first values they receive)."""

    def publish(self, topic: str, payload: str) -> None:
        if topic == STATE_TOPIC:
            LOGGER.info("[dry run] would publish %s %s", topic, payload)

    def close(self) -> None:
        pass


def _raise_system_exit(signum, frame) -> None:
    # systemd stops the service with SIGTERM. Turning it into SystemExit
    # runs run()'s finally block: children stopped, "offline" published.
    raise SystemExit(0)


def run(dry_run: bool = False) -> None:
    config = config_from_env(os.environ)
    LOGGER.info(
        "Gas collector for meter %d: %d ft³/count, dial offset %d ft³",
        config.meter_id,
        config.ft3_per_count,
        config.dial_offset_ft3,
    )
    signal.signal(signal.SIGTERM, _raise_system_exit)

    pipeline = RadioPipeline(
        rtl_tcp_command(),
        rtlamr_command(config, binary=RTLAMR_BINARY),
        port_listening=lambda: is_port_listening(read_proc_net_tcp(), RTL_TCP_PORT),
    )
    publisher: MqttPublisher | LogPublisher = LogPublisher() if dry_run else MqttPublisher(config)
    state = CollectorState(validator=ValidatorState(), watchdog=WatchdogState(last_reading_at=time.time()))

    try:
        while True:
            now = time.time()
            if should_restart(state.watchdog, pipeline.is_running(), now):
                if state.watchdog.last_restart_attempt_at == 0.0:
                    LOGGER.info("Starting radio pipeline")
                else:
                    LOGGER.warning(
                        "Restarting radio pipeline (running=%s, %.0fs since last reading, %d failed restart(s))",
                        pipeline.is_running(),
                        now - state.watchdog.last_reading_at,
                        state.watchdog.consecutive_restart_failures,
                    )
                state = replace(state, watchdog=after_restart_attempt(state.watchdog, now))
                try:
                    pipeline.start()
                except (RadioStartError, OSError):
                    LOGGER.exception("Radio pipeline failed to start -- will retry")

            lines = pipeline.read_lines(LOOP_INTERVAL_SECONDS)
            now = time.time()
            state, state_payload = process_lines(state, lines, now, config)
            if state_payload is not None:
                publisher.publish(STATE_TOPIC, state_payload)
                LOGGER.debug("Published %s", state_payload)

            health_status = compute_health_status(state.watchdog, now)
            if health_status != HEALTH_STATUS_OK:
                LOGGER.warning("Collector health: %s", health_status)
            publisher.publish(HEALTH_TOPIC, build_health_payload(state.watchdog, now))
    finally:
        pipeline.stop()
        publisher.close()
