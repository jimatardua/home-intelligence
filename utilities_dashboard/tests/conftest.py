"""A minimal HA recorder database for the Utilities page tests: just the
statistics and states tables/columns the readers use (checked against
domus's database, 2026-12-11)."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo("America/Denver")


def local(y, mo, d, h=0, mi=0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


class FakeRecorder:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._stat_ids: dict[str, int] = {}
        self._entity_ids: dict[str, int] = {}

    def _stat(self, statistic_id: str) -> int:
        if statistic_id not in self._stat_ids:
            self._stat_ids[statistic_id] = len(self._stat_ids) + 1
            self.conn.execute("INSERT INTO statistics_meta VALUES (?, ?)", (self._stat_ids[statistic_id], statistic_id))
        return self._stat_ids[statistic_id]

    def hourly(self, statistic_id: str, start: datetime, rows: list[tuple[float | None, float | None]]) -> None:
        """Consecutive hourly rows (state, sum) from `start`."""
        mid = self._stat(statistic_id)
        for i, (state, total) in enumerate(rows):
            self.conn.execute("INSERT INTO statistics VALUES (?, ?, ?, ?)", (mid, start.timestamp() + i * 3600, state, total))

    def hourly_at(self, statistic_id: str, at: datetime, state: float | None, total: float | None) -> None:
        mid = self._stat(statistic_id)
        self.conn.execute("INSERT INTO statistics VALUES (?, ?, ?, ?)", (mid, at.timestamp(), state, total))

    def short(self, statistic_id: str, start: datetime, rows: list[tuple[float | None, float | None]]) -> None:
        mid = self._stat(statistic_id)
        for i, (state, total) in enumerate(rows):
            self.conn.execute(
                "INSERT INTO statistics_short_term VALUES (?, ?, ?, ?)", (mid, start.timestamp() + i * 300, state, total)
            )

    def state(self, entity_id: str, value: str, at: datetime) -> None:
        if entity_id not in self._entity_ids:
            self._entity_ids[entity_id] = len(self._entity_ids) + 1
            self.conn.execute("INSERT INTO states_meta VALUES (?, ?)", (self._entity_ids[entity_id], entity_id))
        self.conn.execute(
            "INSERT INTO states (metadata_id, state, last_updated_ts) VALUES (?, ?, ?)",
            (self._entity_ids[entity_id], value, at.timestamp()),
        )


def create_schema(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT)")
    for table in ("statistics", "statistics_short_term"):
        conn.execute(f"CREATE TABLE {table} (metadata_id INTEGER, start_ts REAL, state REAL, sum REAL)")
    conn.execute("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT)")
    conn.execute("CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL, attributes_id INTEGER)")
    conn.execute("CREATE TABLE state_attributes (attributes_id INTEGER PRIMARY KEY, shared_attrs TEXT)")


@pytest.fixture
def recorder():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    yield FakeRecorder(conn)
    conn.close()
