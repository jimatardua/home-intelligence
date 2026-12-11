"""CLI entry point: generates the Utilities page (index.html + data.json).

Run every 5 minutes by cron on domus. Pure local recorder reads, no
external calls; the page refetches data.json every 60 s in between.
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
from utilities_dashboard.render import DashboardContext, render_data_json, render_html
from utilities_dashboard.summary import build_summaries


def _build_context(db_path: Path, now: dt_module.datetime) -> DashboardContext:
    conn = open_recorder_db(db_path)
    try:
        return DashboardContext(generated_at=now, utilities=build_summaries(conn, now))
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    ctx = _build_context(args.db_path, dt_module.datetime.now(LOCAL_TZ))
    atomic_write_text(args.output_dir / "index.html", render_html(ctx))
    atomic_write_text(args.output_dir / "data.json", render_data_json(ctx))
    install_favicon_files(args.output_dir)
    print(f"Wrote {args.output_dir}/index.html, data.json, and favicon files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
