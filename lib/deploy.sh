#!/usr/bin/env bash
set -euo pipefail
core=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
export PYTHONDONTWRITEBYTECODE=1
config=$(python3 -B "$core/lib/nas_paths.py")
mode=$(NAS_HOST_CONFIG="$config" python3 -B -c 'import json,os; print(json.load(open(os.environ["NAS_HOST_CONFIG"])).get("execution",{}).get("mode",""))')
[[ $mode == user ]] || { echo 'Garden requires an explicit ordinary-user instance; system Docker entry is not supported.' >&2; exit 1; }
export NAS_HOST_CONFIG="$config"
exec /usr/bin/python3 -B "$core/lib/deploy.py" "$@"
