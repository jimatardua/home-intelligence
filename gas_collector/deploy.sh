#!/usr/bin/env bash
# Deploys the gas_collector package to mrteeny and prints (does not
# execute) the remaining one-time manual steps -- the rtlamr binary, the
# MQTT password file, and the systemd unit -- since those touch host-level
# state meant to be reviewed and run deliberately, as govee_collector's
# deploy.sh does.
#
# Usage: gas_collector/deploy.sh
set -euo pipefail

HOST="mrteeny.ardua.lan"
REMOTE_DIR="/opt/home-intelligence/gas_collector"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Syncing gas_collector/ to ${HOST}:${REMOTE_DIR}"
ssh "$HOST" "mkdir -p ${REMOTE_DIR}"
rsync -av --delete \
  --exclude '.venv' \
  --exclude '__pycache__' \
  --exclude '.pytest_cache' \
  --exclude 'tests' \
  --exclude 'deploy.sh' \
  "${SCRIPT_DIR}/" "${HOST}:${REMOTE_DIR}/"

echo "==> Sync complete."
echo
echo "The following steps are NOT run automatically -- they touch this"
echo "host's installed packages, a secret file, and an enabled systemd"
echo "service. Review and run them deliberately:"
echo
cat <<'EOF'
--- 1. Radio software (one-time; already done on mrteeny 2026-12-10) --------

sudo apt-get install -y rtl-sdr python3-paho-mqtt golang-go

# Keep the kernel's DVB-T TV driver off the dongle:
sudo tee /etc/modprobe.d/blacklist-rtl-sdr-dvb.conf >/dev/null <<'CONF'
blacklist dvb_usb_rtl28xxu
blacklist rtl2832_sdr
blacklist rtl2832
blacklist r820t
CONF
sudo modprobe -r rtl2832_sdr dvb_usb_rtl28xxu rtl2832 r820t || true

# rtlamr, pinned to the version tested on 2026-12-10:
GOFLAGS=-p=1 go install github.com/bemasher/rtlamr@v0.9.7
sudo install -m 755 ~/go/bin/rtlamr /usr/local/bin/rtlamr

--- 2. MQTT credentials (one-time, do NOT commit this file) ------------------

Create the gas-collector MQTT login in the Mosquitto add-on first (see
docs/gas-meter.md -- the add-on's options endpoint is a FULL replace), then:

    sudo tee /etc/gas-collector.env >/dev/null <<'ENV'
    MQTT_PASSWORD=<the password set for the gas-collector MQTT login>
    ENV
    sudo chmod 600 /etc/gas-collector.env

--- 3. systemd unit -----------------------------------------------------------

Only once the calibration has been checked against a bill (docs/gas-meter.md):
HA's statistics keep whatever is published first.

sudo cp /opt/home-intelligence/gas_collector/systemd/gas-collector.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gas-collector

--- 4. Verify ------------------------------------------------------------------

journalctl -u gas-collector -f
mosquitto_sub -h domus.ardua.lan -u gas-collector -P '<password>' -t 'gas_meter/#' -v
EOF
