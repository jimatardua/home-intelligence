"""A minimal in-memory recorder DB (just states_meta + states) for the
odometer lookups, same shape as the other packages' test fixtures."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo("America/Denver")
NOW = datetime(2026, 12, 11, 15, 0, tzinfo=TZ)


class Recorder:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._ids: dict[str, int] = {}

    def add(self, entity_id: str, state: str, at: datetime) -> None:
        if entity_id not in self._ids:
            self._ids[entity_id] = len(self._ids) + 1
            self.conn.execute("INSERT INTO states_meta VALUES (?, ?)", (self._ids[entity_id], entity_id))
        self.conn.execute(
            "INSERT INTO states (metadata_id, state, last_updated_ts) VALUES (?, ?, ?)",
            (self._ids[entity_id], state, at.timestamp()),
        )
        self.conn.commit()


def _schema(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    conn.execute("CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL, attributes_id INTEGER)")


@pytest.fixture
def recorder():
    conn = sqlite3.connect(":memory:")
    _schema(conn)
    yield Recorder(conn)
    conn.close()


@pytest.fixture
def recorder_file(tmp_path):
    """The same, as a file -- the CLI opens the DB by path, read-only."""
    path = tmp_path / "home-assistant_v2.db"
    conn = sqlite3.connect(path)
    _schema(conn)
    yield Recorder(conn), path
    conn.close()
