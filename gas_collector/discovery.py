"""Home Assistant MQTT-discovery config for the gas meter.

Pure functions, no MQTT I/O, so the payloads are unit-testable. Two HA
devices, following govee_collector's layout:

- **Gas Meter**: the total in CCF (the number on the dials and on
  Enbridge's bills) as a `gas` / `total_increasing` sensor, which is what
  gives it long-term statistics; plus the raw ERT count as a diagnostic.
- **Gas Collector**: Problem / Status / Seconds Since Last Reading, the
  same three health entities govee_collector publishes.

The total deliberately has no `expire_after`: a cumulative meter reading
doesn't go stale the way a temperature does, and a gap in readings is
reported by the health entities instead. If the collector itself goes
away, the MQTT last will marks every entity unavailable.
"""

from __future__ import annotations

from gas_collector.config import MeterConfig

DISCOVERY_PREFIX = "homeassistant"
STATE_TOPIC = "gas_meter/state"
STATUS_TOPIC = "gas_meter/collector/status"
HEALTH_TOPIC = "gas_meter/collector/health"

STATUS_PAYLOAD_AVAILABLE = "online"
STATUS_PAYLOAD_NOT_AVAILABLE = "offline"

COLLECTOR_DEVICE_ID = "gas_collector"
COLLECTOR_DEVICE_NAME = "Gas Collector"


def _availability() -> dict:
    return {
        "availability_topic": STATUS_TOPIC,
        "payload_available": STATUS_PAYLOAD_AVAILABLE,
        "payload_not_available": STATUS_PAYLOAD_NOT_AVAILABLE,
    }


def _meter_device_key(config: MeterConfig) -> str:
    return f"gas_meter_{config.meter_id}"


def _meter_device(config: MeterConfig) -> dict:
    return {
        "identifiers": [_meter_device_key(config)],
        "name": "Gas Meter",
        "manufacturer": "Itron",
        "model": "100G DLS ERT on Schlumberger 400A",
        "serial_number": str(config.meter_id),
    }


def _collector_device() -> dict:
    return {"identifiers": [COLLECTOR_DEVICE_ID], "name": COLLECTOR_DEVICE_NAME}


def total_discovery(config: MeterConfig) -> tuple[str, dict]:
    key = _meter_device_key(config)
    return (
        f"{DISCOVERY_PREFIX}/sensor/{key}/total/config",
        {
            "name": "Total",
            "unique_id": f"{key}_total",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.total_ccf }}",
            "unit_of_measurement": "CCF",
            "device_class": "gas",
            "state_class": "total_increasing",
            "suggested_display_precision": 2,
            "qos": 1,
            **_availability(),
            "has_entity_name": True,
            "device": _meter_device(config),
        },
    )


def raw_count_discovery(config: MeterConfig) -> tuple[str, dict]:
    key = _meter_device_key(config)
    return (
        f"{DISCOVERY_PREFIX}/sensor/{key}/ert_count/config",
        {
            "name": "ERT Count",
            "unique_id": f"{key}_ert_count",
            "state_topic": STATE_TOPIC,
            "value_template": "{{ value_json.consumption_count }}",
            # No state_class: this is for debugging the calibration, and
            # must not grow a second set of long-term statistics.
            "entity_category": "diagnostic",
            "qos": 1,
            **_availability(),
            "has_entity_name": True,
            "device": _meter_device(config),
        },
    )


def problem_discovery() -> tuple[str, dict]:
    return (
        f"{DISCOVERY_PREFIX}/binary_sensor/{COLLECTOR_DEVICE_ID}/problem/config",
        {
            "name": "Problem",
            "unique_id": f"{COLLECTOR_DEVICE_ID}_problem",
            "state_topic": HEALTH_TOPIC,
            "value_template": "{{ 'ON' if value_json.status != 'ok' else 'OFF' }}",
            "device_class": "problem",
            "qos": 1,
            **_availability(),
            "has_entity_name": True,
            "device": _collector_device(),
        },
    )


def status_discovery() -> tuple[str, dict]:
    return (
        f"{DISCOVERY_PREFIX}/sensor/{COLLECTOR_DEVICE_ID}/status/config",
        {
            "name": "Status",
            "unique_id": f"{COLLECTOR_DEVICE_ID}_status",
            "state_topic": HEALTH_TOPIC,
            "value_template": "{{ value_json.status }}",
            "qos": 1,
            **_availability(),
            "has_entity_name": True,
            "device": _collector_device(),
        },
    )


def stale_seconds_discovery() -> tuple[str, dict]:
    return (
        f"{DISCOVERY_PREFIX}/sensor/{COLLECTOR_DEVICE_ID}/stale_seconds/config",
        {
            "name": "Seconds Since Last Reading",
            "unique_id": f"{COLLECTOR_DEVICE_ID}_stale_seconds",
            "state_topic": HEALTH_TOPIC,
            "value_template": "{{ value_json.seconds_since_last_reading }}",
            "unit_of_measurement": "s",
            "device_class": "duration",
            "state_class": "measurement",
            "qos": 1,
            **_availability(),
            "has_entity_name": True,
            "device": _collector_device(),
        },
    )


def all_discovery_messages(config: MeterConfig) -> list[tuple[str, dict]]:
    return [
        total_discovery(config),
        raw_count_discovery(config),
        problem_discovery(),
        status_discovery(),
        stale_seconds_discovery(),
    ]
