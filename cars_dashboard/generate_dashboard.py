"""CLI entry point: generates the Cars page (index.html + data.json).

Run every 5 minutes by cron on domus. Pure local reads (HA's recorder and
the tire-rotation log), no external calls; the page refetches data.json
every 60 s in between.
"""

from __future__ import annotations

import argparse
import datetime as dt_module
import sys
from pathlib import Path

from energy_report.archive_loader import LOCAL_TZ
from energy_report.ha_recorder import open_recorder_db
from site_shared.favicon import install_favicon_files
from site_shared.output import atomic_write_text
from tire_rotation.rotations import DEFAULT_LOG_PATH

from cars_dashboard.render import render_data_json, render_html
from cars_dashboard.summary import CarsPage, build_page


def _build_page(db_path: Path, tire_log: Path, now: dt_module.datetime) -> CarsPage:
    conn = open_recorder_db(db_path)
    try:
        return build_page(conn, now, tire_log)
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--tire-log", type=Path, default=DEFAULT_LOG_PATH)
    args = parser.parse_args()

    page = _build_page(args.db_path, args.tire_log, dt_module.datetime.now(LOCAL_TZ))
    atomic_write_text(args.output_dir / "index.html", render_html(page))
    atomic_write_text(args.output_dir / "data.json", render_data_json(page))
    install_favicon_files(args.output_dir)
    print(f"Wrote {args.output_dir}/index.html, data.json, and favicon files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
