#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
args=(--env-file /etc/claimiq/pilot.env -p claimiq-pilot -f compose.yaml -f compose.pilot.yaml -f compose.aws.yaml)
operations=/etc/claimiq/operations.env
if [[ -f "$operations" ]]; then
  args+=(--env-file "$operations")
fi
if grep -q '^CLAIMIQ_OLLAMA_MODEL=.' /etc/claimiq/pilot.env; then
  args+=(-f compose.llm.yaml)
fi
if grep -q '^CLAIMIQ_POLICY_ARCHIVE=.' /etc/claimiq/pilot.env ||
  { [[ -f "$operations" ]] && grep -q '^CLAIMIQ_POLICY_ARCHIVE=.' "$operations"; }; then
  args+=(-f compose.policy-originals.yaml)
fi
export COMPOSE_PARALLEL_LIMIT=1
exec docker compose "${args[@]}" "$@"
