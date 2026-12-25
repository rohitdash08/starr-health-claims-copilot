"""Sync the synthetic pack to the running local claims service. Python 3.10+."""

import argparse
import base64
import http.client
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path


def index(pack):
    rows = json.loads((pack / "claims_index.json").read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Missing claims")
    seen = set()
    for row in rows:
        cid = row["claim_id"]
        if not re.fullmatch(r"CLM[0-9]{3}", cid) or cid in seen:
            raise ValueError("Invalid or duplicate claim ID")
        seen.add(cid)
        if (
            not isinstance(row["policy_number"], str)
            or not row["policy_number"].strip()
        ):
            raise ValueError("Missing policy")
        files = row["files"]
        if not isinstance(files, list) or not 1 <= len(files) <= 64:
            raise ValueError("Invalid files")
        root = pack / "claims" / cid
        if root.resolve() != root:
            raise ValueError("Unexpected claim directory")
        size = 0
        for name in files:
            if not re.fullmatch(
                r"[A-Za-z0-9_-]+\.(pdf|png|jpe?g)", name, re.IGNORECASE
            ):
                raise ValueError("Unexpected filename")
            path = root / name
            if path.resolve() != path or not path.is_file():
                raise ValueError(f"{cid}: missing or unsafe file")
            count = path.stat().st_size
            size += count
            if not 0 < count <= 20 * 1024**2 or size > 80 * 1024**2:
                raise ValueError(f"{cid}: file size outside upload limits")
    return rows


def request(port, key, payload=None):
    # No proxy, DNS, redirects, remote URLs or credentials in shell arguments.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        connection.request(
            "POST" if payload else "GET",
            "/internal/samples",
            json.dumps(payload).encode() if payload else None,
            {"X-Intake-Key": key, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Claims service returned HTTP {response.status}")
        return json.loads(response.read())
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--env-file", type=Path, default=Path(".env.pilot"))
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument(
        "--network",
        choices=["true", "false"],
        required=True,
        help="Explicit assumption when manifest omits network",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Requeue failed or policy-unavailable unreviewed samples",
    )
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--timeout", type=int, default=1800, help="Seconds per claim")
    args = parser.parse_args()
    pack = args.pack.resolve()
    rows = index(pack)
    print(f"Validated {len(rows)} claims, {sum(len(r['files']) for r in rows)} files")
    if args.check_only:
        return 0
    settings = args.env_file.read_text(encoding="utf-8-sig").splitlines()
    keys = [
        line.split("=", 1)[1].strip().strip("'\"")
        for line in settings
        if line.startswith("INTAKE_KEY=")
    ]
    if len(keys) != 1 or not re.fullmatch(r"[a-fA-F0-9]{64}", keys[0]):
        raise ValueError("Expected a generated INTAKE_KEY in the private env file")
    counts = Counter()
    pages = 0
    decisions = Counter()
    for n, row in enumerate(rows, 1):
        cid = row["claim_id"]
        print(f"[{n}/{len(rows)}] {cid}", end=" ", flush=True)
        folder = pack / "claims" / cid
        data = {
            "claim_id": cid,
            "policy_number": row["policy_number"],
            "files": [
                base64.b64encode((folder / f).read_bytes()).decode()
                for f in row["files"]
            ],
            "network": row.get("network", args.network == "true"),
            "retry_failed": args.retry_failed,
        }
        request(args.port, keys[0], data)
        deadline = time.monotonic() + args.timeout
        while True:
            item = request(args.port, keys[0])["sample-" + cid]
            if item["status"] in ("ready", "failed"):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("Assessment deadline exceeded")
            time.sleep(2)
        state = "policy_unavailable" if item["policy_unavailable"] else item["status"]
        counts[state] += 1
        pages += item["pages"] or 0
        if item["decision"]:
            decisions[item["decision"]] += 1
        print(state, item["decision"] or "-", flush=True)
    print(json.dumps({"counts": counts, "pages": pages, "decisions": decisions}))
    return 0 if counts["ready"] == len(rows) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        http.client.HTTPException,
    ) as exc:
        print(
            str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__,
            "Check paths, private configuration and pilot logs. Rerun to resume.",
            file=sys.stderr,
        )
        sys.exit(2)
