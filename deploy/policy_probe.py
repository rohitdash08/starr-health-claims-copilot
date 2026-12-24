"""Run inside policy via stdin, for Bedrock or Ollama."""

import os
import sys
import time

import httpx

if os.getenv("CLAIMIQ_BEDROCK") != "true":
    base = os.environ["CLAIMIQ_OLLAMA_BASE"].rstrip("/")
    model = os.environ["CLAIMIQ_OLLAMA_MODEL"]
    start = time.monotonic()
    warm = httpx.post(
        base + "/api/generate",
        json={"model": model, "prompt": "", "stream": False, "keep_alive": "15m"},
        timeout=httpx.Timeout(120, connect=5),
        trust_env=False,
    )
    warm.raise_for_status()
    if warm.json().get("done") is not True:
        sys.exit("Ollama model load did not finish")
    print(f"Loaded {model} in {time.monotonic() - start:.1f}s", flush=True)

for attempt in range(30):
    try:
        if httpx.get(
            "http://127.0.0.1:8004/health/ready", timeout=2, trust_env=False
        ).is_success:
            break
    except httpx.TransportError:
        pass
    time.sleep(1)
else:
    sys.exit("Policy service unavailable")

for plan in ("SMART", "FAMILY", "SENIOR"):
    response = httpx.get(
        "http://127.0.0.1:8004/internal/wording/" + plan,
        headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
        timeout=httpx.Timeout(110, connect=5),
        trust_env=False,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("explanation") or not result.get("model"):
        sys.exit(f"{plan} has no live explanation. Check model access and latency.")
    print(plan, result["model"], result["quotes"]["6.1"], result["explanation"])
