"""The radio pipeline: rtl_tcp (owns the USB dongle) feeding rtlamr (decodes).

Both run as child processes of the collector, so systemd manages one
service and the collector can restart the pair when the watchdog says so
(health.py). The command lines and parsing helpers are pure and tested;
RadioPipeline is the thin I/O wrapper around them.

Facts from the 2026-12-10 bench test on mrteeny (docs/gas-meter.md):
- `-symbollength=32` is required: rtlamr's default sample rate is more
  than a Pi 3 can keep up with, and it silently drops most messages.
- rtl_tcp can ignore SIGTERM, so stopping escalates to SIGKILL.
"""

from __future__ import annotations

import logging
import os
import select
import subprocess
import time
from collections.abc import Callable

from gas_collector.config import MeterConfig

LOGGER = logging.getLogger(__name__)

RTL_TCP_HOST = "127.0.0.1"
RTL_TCP_PORT = 1234
RTLAMR_SYMBOL_LENGTH = 32

STOP_GRACE_SECONDS = 3.0
LISTEN_TIMEOUT_SECONDS = 15.0
LISTEN_POLL_SECONDS = 0.25

# rtlamr's JSON lines are a few hundred bytes. Anything far longer is
# garbage, and buffering it without limit could exhaust the Pi's memory.
MAX_LINE_BYTES = 64 * 1024

TCP_STATE_LISTEN = "0A"


class RadioStartError(RuntimeError):
    pass


def rtl_tcp_command(binary: str = "rtl_tcp", port: int = RTL_TCP_PORT) -> list[str]:
    # Bound to loopback: the raw radio stream is never exposed on the LAN.
    return [binary, "-a", RTL_TCP_HOST, "-p", str(port)]


def rtlamr_command(config: MeterConfig, binary: str = "rtlamr", port: int = RTL_TCP_PORT) -> list[str]:
    return [
        binary,
        f"-server={RTL_TCP_HOST}:{port}",
        "-msgtype=scm+",
        f"-filterid={config.meter_id}",
        "-format=json",
        # Every transmission, not just changed ones: repeats with an
        # unchanged counter are what tell the watchdog the radio still works.
        "-unique=false",
        f"-symbollength={RTLAMR_SYMBOL_LENGTH}",
    ]


def is_port_listening(proc_net_tcp: str, port: int) -> bool:
    """True if /proc/net/tcp's contents show a socket listening on `port`.

    Reading the kernel's socket table avoids probing rtl_tcp with a test
    connection, which it would treat as a real client.
    Line format: `sl local_address rem_address st ...`, with
    local_address as hex `IP:PORT` and st `0A` for LISTEN.
    """
    for line in proc_net_tcp.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        _, _, port_hex = fields[1].partition(":")
        try:
            local_port = int(port_hex, 16)
        except ValueError:
            continue
        if local_port == port and fields[3] == TCP_STATE_LISTEN:
            return True
    return False


def read_proc_net_tcp() -> str:
    with open("/proc/net/tcp", encoding="ascii") as handle:
        return handle.read()


class LineBuffer:
    """Turns arbitrary chunks of bytes into complete lines.

    Pure apart from its own buffer. A line longer than MAX_LINE_BYTES is
    discarded up to its next newline instead of being kept in memory.
    """

    def __init__(self, max_line_bytes: int = MAX_LINE_BYTES) -> None:
        self._buffer = b""
        self._max_line_bytes = max_line_bytes
        self._discarding = False

    def feed(self, chunk: bytes) -> list[str]:
        self._buffer += chunk
        lines: list[str] = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                break
            raw, self._buffer = self._buffer[:newline], self._buffer[newline + 1 :]
            if self._discarding:
                self._discarding = False
                continue
            lines.append(raw.decode("utf-8", errors="replace"))
        if len(self._buffer) > self._max_line_bytes:
            LOGGER.warning("Discarding an overlong line from rtlamr (%d bytes so far)", len(self._buffer))
            self._buffer = b""
            self._discarding = True
        return lines


def _stop_process(process: subprocess.Popen, name: str, grace_seconds: float) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        LOGGER.warning("%s ignored SIGTERM for %.0fs -- killing it", name, grace_seconds)
        process.kill()
        process.wait()


class RadioPipeline:
    def __init__(
        self,
        rtl_tcp_cmd: list[str],
        rtlamr_cmd: list[str],
        port_listening: Callable[[], bool],
        listen_timeout_seconds: float = LISTEN_TIMEOUT_SECONDS,
        stop_grace_seconds: float = STOP_GRACE_SECONDS,
    ) -> None:
        self._rtl_tcp_cmd = rtl_tcp_cmd
        self._rtlamr_cmd = rtlamr_cmd
        self._port_listening = port_listening
        self._listen_timeout_seconds = listen_timeout_seconds
        self._stop_grace_seconds = stop_grace_seconds
        self._rtl_tcp: subprocess.Popen | None = None
        self._rtlamr: subprocess.Popen | None = None
        self._lines = LineBuffer()

    def start(self) -> None:
        """Starts rtl_tcp, waits for it to listen, then starts rtlamr.

        Raises RadioStartError (after cleaning up) if rtl_tcp exits or never
        starts listening -- typically the dongle is unplugged or claimed by
        another process.
        """
        self.stop()
        self._lines = LineBuffer()
        # stdout/stderr are inherited, so both tools' own logs land in the
        # service's journal next to the collector's.
        self._rtl_tcp = subprocess.Popen(self._rtl_tcp_cmd, stdin=subprocess.DEVNULL)

        deadline = time.monotonic() + self._listen_timeout_seconds
        while not self._port_listening():
            if self._rtl_tcp.poll() is not None:
                code = self._rtl_tcp.returncode
                self.stop()
                raise RadioStartError(f"rtl_tcp exited with code {code} before listening")
            if time.monotonic() > deadline:
                self.stop()
                raise RadioStartError(f"rtl_tcp was not listening after {self._listen_timeout_seconds:.0f}s")
            time.sleep(LISTEN_POLL_SECONDS)

        self._rtlamr = subprocess.Popen(self._rtlamr_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        LOGGER.info("Radio pipeline started (rtl_tcp pid %d, rtlamr pid %d)", self._rtl_tcp.pid, self._rtlamr.pid)

    def is_running(self) -> bool:
        return all(p is not None and p.poll() is None for p in (self._rtl_tcp, self._rtlamr))

    def read_lines(self, timeout_seconds: float) -> list[str]:
        """Waits up to `timeout_seconds` for output from rtlamr and returns
        any complete lines. Returns [] on timeout, or at once if rtlamr
        isn't running."""
        if self._rtlamr is None or self._rtlamr.stdout is None or self._rtlamr.poll() is not None:
            time.sleep(timeout_seconds)
            return []
        fd = self._rtlamr.stdout.fileno()
        readable, _, _ = select.select([fd], [], [], timeout_seconds)
        if not readable:
            return []
        chunk = os.read(fd, 65536)
        if not chunk:
            # EOF: rtlamr has exited or is exiting. If it closed its output
            # but lingers, stop it so is_running() reports the truth.
            try:
                self._rtlamr.wait(timeout=self._stop_grace_seconds)
            except subprocess.TimeoutExpired:
                _stop_process(self._rtlamr, "rtlamr", self._stop_grace_seconds)
            return []
        return self._lines.feed(chunk)

    def stop(self) -> None:
        """Stops rtlamr, then rtl_tcp. Safe to call at any time, repeatedly."""
        if self._rtlamr is not None:
            _stop_process(self._rtlamr, "rtlamr", self._stop_grace_seconds)
            if self._rtlamr.stdout is not None:
                self._rtlamr.stdout.close()
            self._rtlamr = None
        if self._rtl_tcp is not None:
            _stop_process(self._rtl_tcp, "rtl_tcp", self._stop_grace_seconds)
            self._rtl_tcp = None
