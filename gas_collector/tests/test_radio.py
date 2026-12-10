from __future__ import annotations

import sys
import textwrap
import time

import pytest

from gas_collector.config import MeterConfig
from gas_collector.radio import (
    LineBuffer,
    RadioPipeline,
    RadioStartError,
    is_port_listening,
    rtl_tcp_command,
    rtlamr_command,
)

# Trimmed /proc/net/tcp: rtl_tcp listening on 127.0.0.1:1234 (0x04D2),
# an established SSH connection, and a listener on another port.
PROC_NET_TCP = textwrap.dedent(
    """\
      sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode
       0: 0100007F:04D2 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 111 1
       1: C280A8C0:0016 0A80A8C0:D431 01 00000000:00000000 02:000A7F2B 00000000     0        0 222 4
       2: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000     0        0 333 1
    """
)


def test_rtl_tcp_binds_loopback_only():
    assert rtl_tcp_command() == ["rtl_tcp", "-a", "127.0.0.1", "-p", "1234"]


def test_rtlamr_command_carries_the_tested_settings():
    command = rtlamr_command(MeterConfig(), binary="/usr/local/bin/rtlamr")

    assert command[0] == "/usr/local/bin/rtlamr"
    assert "-server=127.0.0.1:1234" in command
    assert "-msgtype=scm+" in command
    assert "-filterid=95768604" in command
    assert "-format=json" in command
    assert "-unique=false" in command
    assert "-symbollength=32" in command


def test_port_listening_found():
    assert is_port_listening(PROC_NET_TCP, 1234)


def test_port_not_listening_when_absent():
    assert not is_port_listening(PROC_NET_TCP, 1235)


def test_established_connection_is_not_listening():
    # Port 22 (0x16) appears established on line 1; it also listens on
    # line 2, so check a port that only appears in a non-LISTEN row.
    established_only = PROC_NET_TCP.splitlines()[0] + "\n" + PROC_NET_TCP.splitlines()[2]

    assert not is_port_listening(established_only, 22)


def test_port_listening_tolerates_junk_lines():
    assert not is_port_listening("header\n\ngarbage\n  0: nothex:ZZZZ 0 0A\n", 1234)


def test_line_buffer_joins_partial_chunks():
    buffer = LineBuffer()

    assert buffer.feed(b'{"a":') == []
    assert buffer.feed(b'1}\n{"b":2}\n{"c"') == ['{"a":1}', '{"b":2}']
    assert buffer.feed(b":3}\n") == ['{"c":3}']


def test_line_buffer_survives_invalid_utf8():
    assert LineBuffer().feed(b"\xff\xfe\n") == ["��"]


def test_line_buffer_discards_an_overlong_line_and_recovers():
    buffer = LineBuffer(max_line_bytes=10)

    assert buffer.feed(b"x" * 20) == []
    assert buffer.feed(b"yyy\nok\n") == ["ok"]


# --- RadioPipeline against fake executables -----------------------------------


def _script(tmp_path, name: str, body: str) -> list[str]:
    path = tmp_path / name
    path.write_text(textwrap.dedent(body))
    return [sys.executable, str(path)]


FAKE_RTL_TCP = """\
    import time
    time.sleep(60)
"""

FAKE_RTL_TCP_IGNORES_SIGTERM = """\
    import signal, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(60)
"""

FAKE_RTLAMR = """\
    import sys, time
    print('{"Type":"SCM+","Message":{"EndpointID":95768604,"Consumption":178962}}', flush=True)
    time.sleep(60)
"""


def _read_until_lines(pipeline: RadioPipeline, deadline_seconds: float = 5.0) -> list[str]:
    deadline = time.monotonic() + deadline_seconds
    while time.monotonic() < deadline:
        lines = pipeline.read_lines(0.5)
        if lines:
            return lines
    return []


def test_pipeline_reads_rtlamr_output_and_stops_cleanly(tmp_path):
    pipeline = RadioPipeline(
        _script(tmp_path, "rtl_tcp.py", FAKE_RTL_TCP),
        _script(tmp_path, "rtlamr.py", FAKE_RTLAMR),
        port_listening=lambda: True,
    )
    try:
        pipeline.start()
        assert pipeline.is_running()
        assert _read_until_lines(pipeline) == ['{"Type":"SCM+","Message":{"EndpointID":95768604,"Consumption":178962}}']
    finally:
        pipeline.stop()
    assert not pipeline.is_running()


def test_stop_kills_an_rtl_tcp_that_ignores_sigterm(tmp_path):
    pipeline = RadioPipeline(
        _script(tmp_path, "rtl_tcp.py", FAKE_RTL_TCP_IGNORES_SIGTERM),
        _script(tmp_path, "rtlamr.py", FAKE_RTLAMR),
        port_listening=lambda: True,
        stop_grace_seconds=0.5,
    )
    pipeline.start()
    time.sleep(0.3)  # let the fake install its SIGTERM handler

    started = time.monotonic()
    pipeline.stop()

    assert time.monotonic() - started < 5
    assert not pipeline.is_running()


def test_pipeline_reports_not_running_when_rtlamr_exits(tmp_path):
    pipeline = RadioPipeline(
        _script(tmp_path, "rtl_tcp.py", FAKE_RTL_TCP),
        _script(tmp_path, "rtlamr.py", "print('bye', flush=True)\n"),
        port_listening=lambda: True,
    )
    try:
        pipeline.start()
        _read_until_lines(pipeline)
        deadline = time.monotonic() + 5
        while pipeline.is_running() and time.monotonic() < deadline:
            pipeline.read_lines(0.2)
        assert not pipeline.is_running()
    finally:
        pipeline.stop()


def test_start_fails_cleanly_if_rtl_tcp_exits(tmp_path):
    pipeline = RadioPipeline(
        _script(tmp_path, "rtl_tcp.py", "raise SystemExit(3)\n"),
        _script(tmp_path, "rtlamr.py", FAKE_RTLAMR),
        port_listening=lambda: False,
    )

    with pytest.raises(RadioStartError, match="code 3"):
        pipeline.start()
    assert not pipeline.is_running()


def test_start_times_out_if_rtl_tcp_never_listens(tmp_path):
    pipeline = RadioPipeline(
        _script(tmp_path, "rtl_tcp.py", FAKE_RTL_TCP),
        _script(tmp_path, "rtlamr.py", FAKE_RTLAMR),
        port_listening=lambda: False,
        listen_timeout_seconds=0.5,
        stop_grace_seconds=0.5,
    )

    with pytest.raises(RadioStartError, match="not listening"):
        pipeline.start()
    assert not pipeline.is_running()


def test_read_lines_without_a_running_pipeline_just_waits():
    pipeline = RadioPipeline(["unused"], ["unused"], port_listening=lambda: True)

    started = time.monotonic()
    assert pipeline.read_lines(0.1) == []
    assert time.monotonic() - started >= 0.1


def test_stop_is_safe_before_start_and_repeated():
    pipeline = RadioPipeline(["unused"], ["unused"], port_listening=lambda: True)

    pipeline.stop()
    pipeline.stop()
    assert not pipeline.is_running()
