"""Check the local synthetic pilot, never submit or record an officer decision."""

import argparse
import base64
import json
import time
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pack", type=Path)
    parser.add_argument("--claim", default="CLM001")
    args = parser.parse_args()
    cfg = dotenv_values(".env.pilot", interpolate=False)
    auth = json.loads(cfg["OFFICER_USERS"])
    data = json.loads((args.pack / "claims_index.json").read_text(encoding="utf-8-sig"))
    item = next(c for c in data if c["claim_id"] == args.claim)
    directory = (args.pack / "claims" / args.claim).resolve()
    if directory.parent != (args.pack / "claims").resolve():
        raise ValueError("Unexpected claim directory")
    files = []
    for name in item["files"]:
        file = (directory / name).resolve()
        if file.parent != directory:
            raise ValueError("Unexpected file path")
        files.append(base64.b64encode(file.read_bytes()).decode())
    payload = dict(
        claim_id="pilot-" + uuid4().hex,
        policy_number=item["policy_number"],
        files=files,
        network=True,
    )
    with httpx.Client(
        base_url="http://127.0.0.1:8002",
        trust_env=False,
        auth=("officer1", auth["officer1"]),
        timeout=90,
        headers={"X-ClaimIQ": "desk"},
    ) as client:
        for _ in range(60):
            try:
                if client.get("/health/ready").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        r = client.post("/desk", json=payload)
        r.raise_for_status()
        path = "/desk/" + r.json()["job"]
        for _ in range(300):
            response = client.get(path)
            response.raise_for_status()
            claim = response.json()
            if claim["status"] == "failed":
                raise RuntimeError("Processing failed. Check the private audit trail.")
            if claim["status"] == "ready":
                assessment = claim["assessment"]
                result = assessment["result"]
                print(
                    payload["claim_id"],
                    "ready",
                    result["decision"],
                    "pages",
                    len(assessment["documents"]["pages"]),
                    "ledger lines",
                    len(assessment["ledger"]),
                    "flags",
                    result["fraud_flags"],
                    "reasons",
                    assessment["reasons"],
                )
                preview = client.get(path + "/0/1")
                if not preview.content.startswith(b"\x89PNG"):
                    raise RuntimeError("No source preview")
                if "policy_unavailable" in assessment["reasons"]:
                    raise RuntimeError(
                        "Evidence available. Verify SOAP configuration and retry on a fresh job."
                    )
                print("PASS manual upload, evidence, assessment and preview")
                return
            time.sleep(2)
    raise TimeoutError("Pilot did not finish")


if __name__ == "__main__":
    main()
