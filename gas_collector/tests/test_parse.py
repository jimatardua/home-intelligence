from __future__ import annotations

import json

import pytest

from gas_collector.parse import Reading, parse_rtlamr_line

METER_ID = 95768604

# A real line captured on mrteeny, 2026-12-10.
REAL_SCM_PLUS_LINE = (
    '{"Time":"2026-12-10T14:18:53.351965197-07:00","Offset":0,"Length":49152,'
    '"Type":"SCM+","Message":{"FrameSync":5795,"ProtocolID":30,"EndpointType":156,'
    '"EndpointID":95768604,"Consumption":178960,"Tamper":3080,"PacketCRC":4013}}'
)


def _line(message_type: str, message: dict) -> str:
    return json.dumps({"Time": "2026-12-10T14:00:00-07:00", "Type": message_type, "Message": message})


def test_parses_a_real_scm_plus_line():
    reading = parse_rtlamr_line(REAL_SCM_PLUS_LINE, METER_ID, received_at=1000.0)

    assert reading == Reading(consumption_count=178960, received_at=1000.0)


def test_parses_plain_scm():
    line = _line("SCM", {"ID": METER_ID, "Type": 12, "Consumption": 42})

    assert parse_rtlamr_line(line, METER_ID, 1.0) == Reading(42, 1.0)


def test_tolerates_trailing_newline():
    assert parse_rtlamr_line(REAL_SCM_PLUS_LINE + "\n", METER_ID, 1.0) is not None


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   \n",
        "not json",
        "[1, 2, 3]",
        '"a string"',
        _line("IDM", {"ERTSerialNumber": METER_ID, "LastConsumptionCount": 5}),
        json.dumps({"Type": "SCM+"}),
        json.dumps({"Type": "SCM+", "Message": "oops"}),
        json.dumps({"Type": 7, "Message": {"EndpointID": METER_ID, "Consumption": 1}}),
    ],
)
def test_rejects_lines_that_are_not_readings(line):
    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


def test_ignores_a_neighbours_meter():
    line = _line("SCM+", {"EndpointID": 11111111, "Consumption": 5})

    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


def test_does_not_accept_our_id_under_the_wrong_key():
    # SCM+ carries the ID in EndpointID; an "ID" key must not be trusted.
    line = _line("SCM+", {"ID": METER_ID, "EndpointID": 1, "Consumption": 5})

    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


def test_does_not_match_an_id_sent_as_a_string():
    line = _line("SCM+", {"EndpointID": str(METER_ID), "Consumption": 5})

    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


@pytest.mark.parametrize("consumption", [None, "178960", 1.5, True, -1])
def test_rejects_a_malformed_counter(consumption):
    line = _line("SCM+", {"EndpointID": METER_ID, "Consumption": consumption})

    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


def test_missing_counter_is_rejected():
    line = _line("SCM+", {"EndpointID": METER_ID})

    assert parse_rtlamr_line(line, METER_ID, 1.0) is None


def test_zero_counter_is_valid():
    line = _line("SCM+", {"EndpointID": METER_ID, "Consumption": 0})

    assert parse_rtlamr_line(line, METER_ID, 1.0) == Reading(0, 1.0)
