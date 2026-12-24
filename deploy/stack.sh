#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
args=(--env-file /etc/claimiq/pilot.env -p claimiq-pilot -f compose.yaml -f compose.pilot.yaml -f compose.aws.yaml)
if grep -q '^CLAIMIQ_OLLAMA_MODEL=.' /etc/claimiq/pilot.env; then
  args+=(-f compose.llm.yaml)
fi
export COMPOSE_PARALLEL_LIMIT=1
exec docker compose "${args[@]}" "$@"
