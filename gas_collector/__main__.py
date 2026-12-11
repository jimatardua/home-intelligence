"""CLI entry point: `python3 -m gas_collector [--dry-run]`.

--dry-run runs the radio and validation but publishes nothing; it logs the
state that would be sent. Needs no MQTT credentials. Stop the service
first -- only one program can use the dongle at a time.
"""

from __future__ import annotations

import argparse
import logging
import sys

from gas_collector.collector import run


def main() -> int:
    parser = argparse.ArgumentParser(prog="python3 -m gas_collector")
    parser.add_argument("--dry-run", action="store_true", help="log readings instead of publishing to MQTT")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(dry_run=args.dry_run)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
