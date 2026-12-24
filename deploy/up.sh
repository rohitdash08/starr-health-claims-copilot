#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PARALLEL_LIMIT=1
stack=(bash deploy/stack.sh)
"${stack[@]}" config --quiet
"${stack[@]}" up -d --build
for i in {1..80}; do
  if curl -fsS http://127.0.0.1:8080/ >/dev/null && [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/desk) == 401 ]]; then
    "${stack[@]}" ps -a
    exit 0
  fi
  sleep 3
done
echo 'Portal readiness failed. Inspect bootstrap and worker logs privately.' >&2
exit 1
