#!/usr/bin/env bash
# Deploys the tire_rotation package to domus. Pure Python, imported by
# home_dashboard's generator (like site_shared), plus the log_rotation CLI
# run by hand. No cron entry, nginx location or ha-proxy bind mount.
#
# The rotation log itself lives in /opt/home-intelligence/data/, which this
# script only creates -- it is outside the rsync'd directory, so no deploy
# can delete or overwrite it. See docs/tire-rotation.md.
#
# Usage: tire_rotation/deploy.sh
set -euo pipefail

HOST="domus"
REMOTE_DIR="/opt/home-intelligence/tire_rotation"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Syncing tire_rotation/ to ${HOST}:${REMOTE_DIR}"
ssh "$HOST" "mkdir -p ${REMOTE_DIR} /opt/home-intelligence/data"
rsync -av --delete \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude '.pytest_cache' \
  --exclude 'tests' \
  --exclude 'deploy.sh' \
  "${SCRIPT_DIR}/" "${HOST}:${REMOTE_DIR}/"

echo "==> Sync complete. Log a rotation on domus with:"
echo "    cd /opt/home-intelligence && python3 -m tire_rotation.log_rotation --car <jim|irina> [--date YYYY-MM-DD] [--at HH:MM | --odometer MI]"
