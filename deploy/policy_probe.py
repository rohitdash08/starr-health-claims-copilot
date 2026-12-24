"""Run inside policy via stdin, after the local Ollama model has been pulled."""

import os
import sys

import httpx

for plan in ("SMART", "FAMILY", "SENIOR"):
    response = httpx.get(
        "http://127.0.0.1:8004/internal/wording/" + plan,
        headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
        timeout=25,
        trust_env=False,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("explanation") or not result.get("model"):
        sys.exit(f"{plan} has no live explanation. Check model access and latency.")
    print(plan, result["model"], result["quotes"]["6.1"], result["explanation"])
