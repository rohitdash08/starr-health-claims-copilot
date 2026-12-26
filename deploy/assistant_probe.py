"""Run inside claims. No claim data or network outside Compose."""

import os
import time

import httpx
from claims_service.assistant import Evidence, inference_lease, rank

model = os.environ["CLAIMIQ_OLLAMA_MODEL"]
start = time.monotonic()
with (
    inference_lease(start + 25) as acquired,
    httpx.Client(
        base_url=os.getenv("CLAIMIQ_OLLAMA_BASE", "http://ollama:11434").rstrip("/"),
        timeout=180,
        trust_env=False,
    ) as client,
):
    if not acquired:
        raise SystemExit("Assistant busy. Retry the diagnostic later.")
    result = client.post(
        "/api/generate",
        json={
            "model": model,
            "stream": False,
            "keep_alive": "15m",
            "options": {"num_ctx": 2048, "num_thread": 2},
        },
    )
    result.raise_for_status()
    if not result.json().get("done"):
        raise SystemExit("Ollama preload incomplete")
    print("Preloaded", model, round(time.monotonic() - start, 2), "s", flush=True)
    for attempt in range(2):
        start = time.monotonic()
        _, mode = rank(
            "Why was the kit excluded?",
            [
                Evidence(source="Bill", text="Admission kit"),
                Evidence(source="Policy", text="Admission kits are excluded under 5.1"),
            ],
        )
        print(
            "Evidence ranking",
            mode,
            round(time.monotonic() - start, 2),
            "s",
            flush=True,
        )
        if mode != "local":
            raise SystemExit(
                "Assistant inference failed. Check claims and ollama logs."
            )
