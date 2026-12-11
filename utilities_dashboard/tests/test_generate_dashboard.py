from __future__ import annotations

import json
import sqlite3
import sys

from utilities_dashboard import generate_dashboard
from utilities_dashboard.tests.conftest import FakeRecorder, create_schema, local


def test_main_writes_page_data_and_favicons_from_a_recorder_file(tmp_path, monkeypatch):
    db_path = tmp_path / "home-assistant_v2.db"
    conn = sqlite3.connect(db_path)
    create_schema(conn)
    recorder = FakeRecorder(conn)
    recorder.hourly_at("sensor.gas_meter_total", local(2026, 12, 10, 8), 1790.0, 0.0)
    conn.commit()
    conn.close()
    out = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["generate_dashboard", "--db-path", str(db_path), "--output-dir", str(out)])

    assert generate_dashboard.main() == 0

    data = json.loads((out / "data.json").read_text())
    assert [u["key"] for u in data["utilities"]] == ["electricity", "water", "gas"]
    assert "<title>Utilities</title>" in (out / "index.html").read_text()
    assert (out / "favicon.svg").exists()
