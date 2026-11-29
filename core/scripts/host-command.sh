#!/usr/bin/env bash
set -euo pipefail
core=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
checkout=$(cd -- "$core/.." && pwd -P)
config=${NAS_HOST_CONFIG:-"$checkout/system/config/config.json"}
if [[ $EUID != 0 ]]; then exec sudo -n /usr/bin/env "NAS_HOST_CONFIG=$config" /usr/bin/bash "$core/scripts/host-command.sh" "$@"; fi
export NAS_HOST_CONFIG="$config"
pid=$(pidof dockerd)
[[ $pid =~ ^[0-9]+$ ]] || { echo 'Local Docker daemon unavailable'; exit 1; }
exec nsenter -t "$pid" -m -- /usr/bin/python3 -B "$core/scripts/nasctl.py" "$@"
