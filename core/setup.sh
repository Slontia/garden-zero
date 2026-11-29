#!/usr/bin/env bash
set -euo pipefail
core=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
if [[ ${1:-} == --help || ${1:-} == -h ]]; then exec python3 -B "$core/scripts/initialize.py" --help; fi
if [[ $EUID != 0 ]]; then
  exec sudo /usr/bin/env "NAS_HOST_CONFIG=${NAS_HOST_CONFIG:-}" /usr/bin/bash "$core/setup.sh" "$@"
fi
# Setup inspects the same mounts Docker uses, without starting/reconfiguring Docker.
pid=$(pidof dockerd)
[[ $pid =~ ^[0-9]+$ ]] || { echo 'Start one local Docker Engine first.' >&2; exit 1; }
exec nsenter -t "$pid" -m -- /usr/bin/python3 -B "$core/scripts/initialize.py" "$@"
