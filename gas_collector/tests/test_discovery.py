from __future__ import annotations

import json

from gas_collector.config import MeterConfig
from gas_collector.discovery import (
    HEALTH_TOPIC,
    STATE_TOPIC,
    STATUS_TOPIC,
    all_discovery_messages,
    raw_count_discovery,
    total_discovery,
)

CONFIG = MeterConfig()


def test_total_is_a_gas_statistics_sensor_in_ccf():
    topic, payload = total_discovery(CONFIG)

    assert topic == "homeassistant/sensor/gas_meter_95768604/total/config"
    assert payload["device_class"] == "gas"
    assert payload["state_class"] == "total_increasing"
    assert payload["unit_of_measurement"] == "CCF"
    assert payload["state_topic"] == STATE_TOPIC
    assert payload["value_template"] == "{{ value_json.total_ccf }}"
    assert "expire_after" not in payload


def test_raw_count_has_no_long_term_statistics():
    _, payload = raw_count_discovery(CONFIG)

    assert "state_class" not in payload
    assert payload["entity_category"] == "diagnostic"


def test_every_entity_has_a_unique_id_and_availability():
    messages = all_discovery_messages(CONFIG)
    unique_ids = [payload["unique_id"] for _, payload in messages]

    assert len(unique_ids) == len(set(unique_ids)) == 5
    for _, payload in messages:
        assert payload["availability_topic"] == STATUS_TOPIC
        assert payload["has_entity_name"] is True


def test_topics_are_unique_and_well_formed():
    topics = [topic for topic, _ in all_discovery_messages(CONFIG)]

    assert len(topics) == len(set(topics))
    for topic in topics:
        assert topic.startswith("homeassistant/")
        assert topic.endswith("/config")


def test_health_entities_read_the_health_topic():
    health = [p for _, p in all_discovery_messages(CONFIG) if p["state_topic"] == HEALTH_TOPIC]

    assert {p["name"] for p in health} == {"Problem", "Status", "Seconds Since Last Reading"}


def test_meter_id_flows_into_ids():
    _, payload = total_discovery(MeterConfig(meter_id=123))

    assert payload["unique_id"] == "gas_meter_123_total"
    assert payload["device"]["serial_number"] == "123"


def test_payloads_are_json_serializable():
    for _, payload in all_discovery_messages(CONFIG):
        json.dumps(payload)
