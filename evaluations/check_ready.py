"""Run sequential black-box claims against a private synthetic deployment."""

import argparse
import json
import math
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def require(ok, label):
    if not ok:
        raise ValueError(label)


def validate(payload, legacy=False):
    require(
        set(payload) == {"status", "result"} and payload["status"] == "ready", "status"
    )
    result = payload["result"]
    require(
        set(result)
        == (
            {"decision", "payable_amount", "fields", "fraud_flags"}
            | (set() if legacy else {"claim_type"})
        ),
        "result keys",
    )
    if not legacy:
        require(result["claim_type"] in {"inpatient", "daycare"}, "claim_type")
    require(result["decision"] in {"approve", "reject", "partial", "query"}, "decision")
    require(
        isinstance(result["fraud_flags"], list)
        and set(result["fraud_flags"])
        <= {
            "duplicate_bill",
            "impossible_dates",
            "name_age_mismatch",
            "total_mismatch",
        },
        "flags",
    )
    fields = result["fields"]
    require(
        set(fields)
        == {
            "patient_name",
            "diagnosis",
            "admission_date",
            "discharge_date",
            "total_billed",
        },
        "fields",
    )
    for amount in (result["payable_amount"], fields["total_billed"]):
        require(
            type(amount) in (int, float) and math.isfinite(amount) and amount >= 0,
            "numeric amount",
        )
    for key in set(fields) - {"total_billed"}:
        require(isinstance(fields[key], str) and bool(fields[key].strip()), key)
    return result


def evaluate(client, base, body, *, legacy=False):
    start = time.monotonic()
    endpoint = base + "/api/eval/claims"
    first = client.post(endpoint, json=body)
    require(
        first.status_code == 202 and set(first.json()) == {"status_url"},
        "POST contract",
    )
    url = first.json()["status_url"]
    require(
        urlsplit(url).netloc == urlsplit(base).netloc
        and urlsplit(url).scheme == urlsplit(base).scheme,
        "wrong status origin",
    )
    require(client.post(endpoint, json=body).json() == first.json(), "duplicate POST")
    while time.monotonic() - start < 600:
        reply = client.get(url)
        require(reply.status_code == 200, "poll failed")
        data = reply.json()
        if data.get("status") == "ready":
            return validate(data, legacy), time.monotonic() - start
        require(data.get("status") in {"queued", "processing"}, "terminal failure")
        time.sleep(1)
    raise TimeoutError("No terminal status within 10 minutes")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument(
        "manifest", type=Path, help="JSON array of exact POST bodies with HTTPS URLs"
    )
    parser.add_argument("--gold", type=Path)
    args = parser.parse_args()
    reference = (
        {
            r["claim_id"]: r
            for r in json.loads(args.gold.read_text(encoding="utf-8-sig"))
        }
        if args.gold
        else {}
    )
    times = []
    errors = []
    correct = 0
    with httpx.Client(timeout=30, trust_env=False) as client:
        for i, body in enumerate(
            json.loads(args.manifest.read_text(encoding="utf-8-sig")), 1
        ):
            result, elapsed = evaluate(client, args.base.rstrip("/"), body)
            times.append(elapsed)
            print(
                i,
                result["decision"],
                result["claim_type"],
                result["fraud_flags"],
                round(elapsed, 2),
                flush=True,
            )
            if ref := reference.get(body["claim_id"]):
                errors.append(abs(result["payable_amount"] - ref["payable_amount"]))
                correct += int(result["decision"] == ref["decision"])
    require(times, "empty run")
    print(
        "claims",
        len(times),
        "p95 seconds",
        sorted(times)[math.ceil(0.95 * len(times)) - 1],
    )
    if errors:
        print(
            "matched",
            len(errors),
            "MAE INR",
            sum(errors) / len(errors),
            "decision accuracy",
            correct / len(errors),
        )


if __name__ == "__main__":
    main()
