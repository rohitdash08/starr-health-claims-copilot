"""Read-only inventory and one synthetic generation. No CLI auto-pull."""

import json
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


def request(path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    with build_opener(ProxyHandler({})).open(
        "http://ollama:11434/api/" + path, body, timeout=120 if body else 3
    ) as response:
        return json.load(response)


def probe(model, api=request):
    expected = model if ":" in model else model + ":latest"
    for attempt in range(30):
        try:
            inventory = api("tags")["models"]
            break
        except (URLError, OSError):
            if attempt == 29:
                raise SystemExit(
                    "Ollama unavailable. Check its logs and Docker memory."
                )
            time.sleep(1)
    entry = next((row for row in inventory if row["name"] == expected), None)
    if not entry or not entry.get("digest"):
        raise SystemExit(
            f"Missing {expected}. Check -Model and -ModelVolume. No pull attempted."
        )
    try:
        result = api(
            "generate",
            {
                "model": expected,
                "prompt": "Respond with just OK.",
                "stream": False,
                "keep_alive": "2m",
                "options": {
                    "temperature": 0,
                    "num_predict": 8,
                    "num_ctx": 2048,
                    "num_thread": 2,
                },
            },
        )
    except (URLError, OSError) as exc:
        raise SystemExit(
            "Inference failed. Check model files and available Docker memory."
        ) from exc
    if not (
        result.get("model") == expected
        and result.get("done") is True
        and result.get("eval_count", 0) > 0
        and result.get("response", "").strip()
    ):
        raise SystemExit("Expected model did not generate a usable response.")
    return expected, entry["digest"]


if __name__ == "__main__":
    name, digest = probe(sys.argv[1])
    print(f"Local inference verified: {name} ({digest})")
