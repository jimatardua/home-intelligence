#!/usr/bin/env bash
# Deploys ha_config/ (HA packages and custom templates kept in this repo) into
# Home Assistant's config directory on domus, then checks the config. Does not
# restart HA: prints the restart (and the one-time configuration.yaml step) to
# run deliberately, like the other deploy scripts here.
#
# Usage: ha_config/deploy.sh
set -euo pipefail

HOST="domus"
HA_CONFIG="/var/lib/homeassistant/homeassistant"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

for sub in packages custom_templates; do
  echo "==> Syncing ha_config/${sub}/ to ${HOST}:${HA_CONFIG}/${sub}/"
  ssh "$HOST" "sudo mkdir -p ${HA_CONFIG}/${sub}"
  # No --delete: other files in these folders may not come from this repo.
  rsync -av --rsync-path="sudo rsync" --chown=root:root \
    "${SCRIPT_DIR}/${sub}/" "${HOST}:${HA_CONFIG}/${sub}/"
done

echo "==> ha core check"
ssh "$HOST" "ha core check"

cat <<'TXT'

Not run automatically -- review and run deliberately:

--- One-time: load packages/ (skip if configuration.yaml already has it) ----

Add near the top of /var/lib/homeassistant/homeassistant/configuration.yaml:

    homeassistant:
      packages: !include_dir_named packages

--- Then restart HA (custom templates and new packages load at startup) -----

ssh domus "ha core check && ha core restart"

--- Check -------------------------------------------------------------------

binary_sensor.ev_charging_stalled, binary_sensor.jim_s_tesla_charge_limit_low,
binary_sensor.irina_s_tesla_charge_limit_low and the two "EV: ..." automations
exist in HA (Settings -> Automations; Developer tools -> States).
TXT
