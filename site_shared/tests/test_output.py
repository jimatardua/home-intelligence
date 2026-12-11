from __future__ import annotations

from site_shared.output import atomic_write_bytes, atomic_write_text


def test_atomic_write_text_creates_parent_dirs_and_writes_utf8(tmp_path):
    target = tmp_path / "a" / "b" / "index.html"

    atomic_write_text(target, "ft³ ✓")

    assert target.read_text(encoding="utf-8") == "ft³ ✓"


def test_atomic_write_text_replaces_existing_file_and_leaves_no_tmp(tmp_path):
    target = tmp_path / "data.json"
    target.write_text("old")

    atomic_write_text(target, "new")

    assert target.read_text() == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data.json"]


def test_atomic_write_bytes_round_trips(tmp_path):
    target = tmp_path / "icon.png"

    atomic_write_bytes(target, b"\x89PNG\x00\xff")

    assert target.read_bytes() == b"\x89PNG\x00\xff"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["icon.png"]
