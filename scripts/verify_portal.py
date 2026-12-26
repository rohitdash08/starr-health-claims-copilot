"""Read-only acceptance checks for the published sample workspace."""

import argparse
import base64
import http.client
import json
import time
from collections import Counter
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--require-model", action="store_true")
    parser.add_argument("--require-search", action="store_true")
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--gold", help="Local gold JSON for offline scoring only")
    args = parser.parse_args()
    gold = {}
    if args.gold:
        with open(args.gold, encoding="utf-8-sig") as f:
            labels = json.load(f)
        gold = {x["claim_id"]: x for x in labels}
        require(len(gold) == len(labels) > 0, "Invalid gold set")
    comparisons = []
    covered = []
    holds = Counter()
    target = urlsplit(args.url)
    require(
        target.scheme == "https"
        or (target.scheme == "http" and target.hostname == "127.0.0.1"),
        "Use HTTPS or loopback",
    )
    require(
        args.count > 0 and not target.username and not target.password,
        "Invalid arguments",
    )
    connection = (
        http.client.HTTPSConnection
        if target.scheme == "https"
        else http.client.HTTPConnection
    )
    headers = {
        "Authorization": "Basic " + base64.b64encode(b"sample-viewer:").decode(),
        "Content-Type": "application/json",
        "X-ClaimIQ": "desk",
    }

    def read(path, data=None, image=False):
        c = connection(target.hostname, target.port, timeout=120)
        try:
            c.request(
                "POST" if data else "GET",
                "/desk/" + path,
                json.dumps(data) if data else None,
                headers,
            )
            response = c.getresponse()
            require(response.status == 200, f"Portal returned HTTP {response.status}")
            body = response.read()
            if image:
                require(body.startswith(b"\x89PNG\r\n\x1a\n"), "Missing PNG preview")
                return None
            return json.loads(body)
        finally:
            c.close()

    rows = []
    times = []
    for page in range(1, (args.count + 11) // 12 + 1):
        start = time.monotonic()
        result = read(f"queue?source=all&page={page}")
        times.append(round(time.monotonic() - start, 3))
        require(result["counts"][0] == args.count, "Wrong number of samples")
        rows.extend(result["rows"])
    require(
        len(rows) == args.count
        and {r["claim_id"] for r in rows}
        == {f"sample-CLM{i:03}" for i in range(1, args.count + 1)},
        "Unexpected claims",
    )
    modes, decisions, flags, missing = Counter(), Counter(), Counter(), Counter()
    pages = lines = citations = 0
    search = None
    diagnostic = None
    probe = None
    probe_seconds = None
    for row in rows:
        require(
            row["source"] == "sample" and row["status"] == "ready", "Sample not ready"
        )
        job = str(UUID(row["job"]))
        detail = read(job)
        require(
            detail["source"] == "sample"
            and detail["claim_id"] == row["claim_id"]
            and not detail["can_submit"]
            and not detail["audit"],
            "Scope violation",
        )
        a = detail["assessment"]
        r = a["result"]
        decisions[r["decision"]] += 1
        if r["decision"] == "query":
            holds.update(set(a["reasons"] + r["fraud_flags"]))
        cid = row["claim_id"].removeprefix("sample-")
        require(
            row.get("eligible_in_full") == detail.get("eligible_in_full"),
            "Coverage mismatch",
        )
        if detail.get("eligible_in_full"):
            require(
                r["decision"] == "approve"
                and not r["fraud_flags"]
                and not a["reasons"],
                "Unsafe coverage",
            )
            covered.append(cid)
        if cid in gold:
            label = gold.pop(cid)
            comparisons.append(
                dict(
                    claim=cid,
                    expected=label["decision"],
                    strict_label="partial" if cid in covered else r["decision"],
                    actual=r["decision"],
                    amount_error=abs(
                        round(r["payable_amount"] - label["payable_amount"], 2)
                    ),
                    reasons=a["reasons"],
                    flags=r["fraud_flags"],
                    deductions=[
                        dict(
                            amount=round(x["billed"] - x["payable"], 2),
                            clauses=x.get("clauses", []),
                        )
                        for x in a["ledger"]
                        if x["billed"] > x["payable"]
                    ],
                )
            )
        flags.update(r["fraud_flags"])
        missing.update(k for k, v in r["fields"].items() if v is None or v == "")
        require("policy_unavailable" not in a["reasons"], "Policy unavailable")
        docs = a["documents"]["pages"]
        require(docs, "No evidence")
        pages += len(docs)
        lines += len(a["ledger"])
        citations += len(a["citations"])
        require(all(x["reason"].strip() for x in a["ledger"]), "Missing line reason")
        require(
            sum(Decimal(str(x["payable"])) for x in a["ledger"])
            == Decimal(str(r["payable_amount"])),
            "Ledger mismatch",
        )
        require(
            all(c["quote"].strip() and c["page"] for c in a["citations"]),
            "Incomplete citation",
        )
        modes[a.get("reasoning", {}).get("state", "unknown")] += 1
        if not probe and a["ledger"]:
            first = docs[0]
            read(f"{job}/{first['ordinal']}/{first['page']}", image=True)
            started = time.monotonic()
            response = read(job + "/assist", {"question": "Why this payable amount?"})
            require(response["evidence"] and response["summary"], "Missing evidence")
            probe = response["mode"]
            diagnostic = response.get("diagnostic")
            probe_seconds = round(time.monotonic()-started,2)
        if args.require_search and search is None and a["citations"]:
            answer = read(
                job + "/assist",
                {
                    "question": "Which policy exclusions apply to gloves and admission kits?"
                },
            )
            search = bool(
                answer.get("semantic")
                and any("§5.1 " in f["source"] for f in answer["evidence"])
            )
        time.sleep(0.22)
    print(
        json.dumps(
            dict(
                claims=len(rows),
                query_reasons=holds,
                eligible_after_exclusions=sorted(covered),
                strict_billed_matches=sum(
                    c["expected"] == c["strict_label"] for c in comparisons
                )
                if comparisons
                else None,
                changed_from_strict_match=[
                    c["claim"]
                    for c in comparisons
                    if c["strict_label"] == c["expected"] != c["actual"]
                ],
                gold_matches=sum(c["expected"] == c["actual"] for c in comparisons),
                gold_compared=len(comparisons),
                unmatched_gold_ids=sorted(gold),
                mismatches=[c for c in comparisons if c["expected"] != c["actual"]],
                pages=pages,
                lines=lines,
                citations=citations,
                missing_fields=missing,
                decisions=decisions,
                flags=flags,
                policy_explanations=modes,
                assistant=probe,
                assistant_diagnostic=diagnostic,
                assistant_seconds=probe_seconds,
                semantic_exclusion_probe=search,
                queue_read_seconds=times,
            ),
            indent=2,
        )
    )
    require(not gold, "Missing gold claims")
    require(probe and citations, "No bill or citation")
    if args.require_search:
        require(search, "No semantic 5.1 hit for policy exclusions")
    if args.require_model:
        require(
            probe == "local"
            and modes["explained"] > 0
            and not modes["citation_mismatch"],
            f"Assistant mode={probe}, policy states={dict(modes)}. Check claims logs.",
        )


if __name__ == "__main__":
    main()
