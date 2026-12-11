"""CLI entry point: writes the control panel's static HTML shell.

Unlike the other three pages' generate scripts, this is **not** meant to
run on cron -- there's no data snapshot baked into the page (see
render.py's docstring), so nothing about the output ever changes between
runs. Run once at deploy time, and again only if render.py itself
changes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from control_panel.render import render_html
from site_shared.favicon import install_favicon_files
from site_shared.output import atomic_write_text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    atomic_write_text(args.output_dir / "index.html", render_html())
    install_favicon_files(args.output_dir)
    print(f"Wrote {args.output_dir}/index.html and favicon files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
