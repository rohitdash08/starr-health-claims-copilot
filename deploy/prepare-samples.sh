#!/usr/bin/env bash
# Run as root on a dedicated ClaimIQ Mumbai host after init.py.
set -euo pipefail
cd "$(dirname "$0")/.."
pack=${1:?Supply the extracted synthetic pack directory}
envfile=/etc/claimiq/pilot.env
test -f "$envfile"
python3 scripts/sync_samples.py "$pack" --network true --check-only
if ! grep -q '^CLAIMIQ_OLLAMA_MODEL=' "$envfile"; then
  echo "CLAIMIQ_OLLAMA_MODEL=qwen2.5:1.5b" >> "$envfile"
fi
if ! grep -q '^CLAIMIQ_SAMPLE_VIEWER=' "$envfile"; then
  echo 'CLAIMIQ_SAMPLE_VIEWER=true' >> "$envfile"
fi
bash deploy/up.sh
stack=(bash deploy/stack.sh)
for attempt in {1..45}; do
  if "${stack[@]}" exec -T ollama ollama list >/dev/null 2>&1; then break; fi
  sleep 2
done
model=$("${stack[@]}" exec -T policy printenv CLAIMIQ_OLLAMA_MODEL)
"${stack[@]}" exec -T ollama ollama pull "$model"
"${stack[@]}" exec -T ollama ollama pull all-minilm:latest
"${stack[@]}" exec -T policy /app/.venv/bin/python -m policy_service.search
"${stack[@]}" exec -T policy /app/.venv/bin/python - < deploy/policy_probe.py
"${stack[@]}" exec -T claims /app/.venv/bin/python - < deploy/assistant_probe.py
python3 scripts/sync_samples.py "$pack" --network true --env-file "$envfile" --retry-failed
python3 scripts/verify_portal.py --require-model --require-search
