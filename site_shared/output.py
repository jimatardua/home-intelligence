"""Atomic file writes for the generated pages.

Every page generator rewrites its `output/` directory from cron while nginx
may be serving it, so a reader must only ever see a whole old file or a
whole new one, never a half-written one. Writing to a temporary file in the
same directory and renaming it over the target gives that: `os.replace` is
atomic on one filesystem.

One copy here instead of the identical helper each generator used to carry.
"""

from __future__ import annotations

import os
from pathlib import Path


def _tmp_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".tmp")


def atomic_write_text(path: Path, content: str) -> None:
    """Writes `content` (UTF-8) to `path` atomically, creating parent dirs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_bytes(path: Path, content: bytes) -> None:
    """Writes `content` to `path` atomically, creating parent dirs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    tmp.write_bytes(content)
    os.replace(tmp, path)
