#!/usr/bin/env bash
# Independent networking/proxy entrypoint. Arguments are private env files, not NAS config.
set -euo pipefail
if [[ $# != 2 ]]; then
  echo 'Usage: start-access.sh /absolute/tailscale.env /absolute/caddy.env' >&2
  exit 2
fi
integration_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
python3 -B "$integration_root/tailscale/start.py" --env-file "$1"
docker_command=(/usr/bin/docker --host unix:///var/run/docker.sock compose --project-name garden-zero-proxy --env-file "$2" -f "$integration_root/caddy/compose.yml" -f "$integration_root/caddy/tailscale.yml")
"${docker_command[@]}" run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile
"${docker_command[@]}" up -d --no-build --pull never --wait --wait-timeout 60 caddy
