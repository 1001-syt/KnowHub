#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec 9>.release.lock
flock -n 9
dc() { docker compose --env-file "${KH_ENV_FILE:?absolute path required}" -f production.yaml "$@"; }
dc config -q
dc build api web pi-runtime
dc stop nginx web worker api pi-runtime
dc up -d --wait mysql redis
dc run --no-deps --rm --entrypoint alembic api upgrade head
dc up -d --no-build --wait
