"""Sequential synthetic test via the real portal. No officer actions or SOAP writes."""

import argparse
import csv
import io
import json
import math
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

import httpx
from check_ready import evaluate

FIELDS = (
    "patient_name",
    "diagnosis",
    "total_billed",
    "admission_date",
    "discharge_date",
)


def same(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return " ".join(a.casefold().split()) == " ".join(b.casefold().split())
    return a == b


FLAGS = ("duplicate_bill", "impossible_dates", "total_mismatch", "name_age_mismatch")


def fraud_metrics(rows):
    labeled = [r for r in rows if "expected_flags" in r]

    def counts(labels):
        tp = fp = fn = 0
        for row in labeled:
            expected = set(row["expected_flags"]) & labels
            actual = set(row.get("flags", [])) & labels
            tp += len(expected & actual)
            fp += len(actual - expected)
            fn += len(expected - actual)
        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
        }

    return {
        "labeled_claims": len(labeled),
        "failed_labeled": sum("failure" in r for r in labeled),
        "micro": counts(set(FLAGS)),
        "per_flag": {flag: counts({flag}) for flag in FLAGS},
    }


def conflicting_label(record):
    """Compare the supplied label to the public decision definitions only."""
    billed, paid = record["total_billed"], record["payable_amount"]
    return not {
        "approve": billed == paid > 0,
        "partial": 0 < paid < billed,
        "reject": paid == 0,
        "query": True,
    }[record["decision"]]


def summary(rows):
    successful = [r for r in rows if "seconds" in r]
    gold = [r for r in rows if r["labeled"]]
    valid = [r for r in gold if "seconds" in r]
    n = len(gold)
    comparisons = {}
    for row in gold:
        expected = row.get("expected_decision", "unknown")
        actual = row.get("decision", "failed")
        counts = comparisons.setdefault(expected, {})
        counts[actual] = counts.get(actual, 0) + 1
    times = sorted(r["seconds"] for r in successful)
    return {
        "submitted": sum(r.get("failure") != "not_attempted" for r in rows),
        "not_attempted": sum(r.get("failure") == "not_attempted" for r in rows),
        "gold_definition_conflicts": sum(r.get("gold_conflict", False) for r in gold),
        "decision_mismatches_at_exact_amount": sum(
            not r["match"] and r["error_inr"] == 0 for r in valid
        ),
        "fraud": fraud_metrics(rows),
        "ready_valid": len(successful),
        "failed": len(rows) - len(successful),
        "gold_expected": n,
        "gold_valid": len(valid),
        "expected_to_actual": comparisons,
        "exact_payable_matches": sum(r["error_inr"] == 0 for r in valid),
        "exact_payable_agreement": sum(r["error_inr"] == 0 for r in valid) / n
        if n
        else None,
        "field_f1": {
            k: 2 * sum(k not in r["miss"] for r in valid) / (n + len(valid))
            if n
            else None
            for k in FIELDS
        },
        "field_matches": {k: sum(k not in r["miss"] for r in valid) for k in FIELDS},
        "micro_f1": 2
        * sum(len(FIELDS) - len(r["miss"]) for r in valid)
        / (len(FIELDS) * (n + len(valid)))
        if n
        else None,
        "decision_accuracy_including_failures": sum(r["match"] for r in valid) / n
        if n
        else None,
        "mae_inr_valid_only": sum(r["error_inr"] for r in valid) / len(valid)
        if valid
        else None,
        "max_error_inr": max((r["error_inr"] for r in valid), default=None),
        "latency_seconds": {
            str(q): times[math.ceil(q * len(times) / 100) - 1] for q in (50, 95, 99)
        }
        if times
        else {},
    }


def save_reports(directory, rows):
    # Only ordinal positions and validated evaluation metrics leave the process.
    columns = (
        "ordinal",
        "labeled",
        "seconds",
        "decision",
        "expected_decision",
        "match",
        "error_inr",
        "miss",
        "flags",
        "expected_flags",
        "failure",
        "gold_conflict",
    )
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns)
    writer.writeheader()
    for number, row in enumerate(rows, 1):
        record = {key: row[key] for key in columns if key in row}
        for key in ("miss", "flags", "expected_flags"):
            if key in record:
                record[key] = "|".join(record[key])
        writer.writerow(dict(record, ordinal=number))
    for name, text in (
        ("claim-level-results.csv", stream.getvalue()),
        ("summary.json", json.dumps(summary(rows), indent=2, allow_nan=False)),
    ):
        path = directory / name
        data = text.encode("utf-8")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        if path.read_bytes() != data:
            raise OSError("Report verification failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pack", type=Path)
    parser.add_argument("--count", type=int, choices=[20, 60], required=True)
    parser.add_argument("--network", choices=["true", "false"], required=True)
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    def load(name):
        return json.loads((args.pack / name).read_text(encoding="utf-8-sig"))

    gold = {r["claim_id"]: r for r in load("gold_set_20.json")}
    index = load("claims_index.json")[: args.count]
    ids = {r["claim_id"] for r in index}
    if len(ids) != args.count or len(gold) != 20 or not set(gold) <= ids:
        raise SystemExit("Index and gold coverage mismatch")
    inconsistent = sorted(
        cid for cid, record in gold.items() if conflicting_label(record)
    )
    print("Gold definition conflicts:", len(inconsistent))
    # An empty list means reviewed and clean. Absence means unlabelled.
    labels = {
        cid: r["fraud_flags"]
        for cid, r in gold.items()
        if r.get("fraud_flags") is not None
    }
    sidecar = args.pack / "fraud_labels.json"
    if sidecar.exists():
        manual = load(sidecar.name)
        if not isinstance(manual, dict) or not set(manual) <= {
            r["claim_id"] for r in load("claims_index.json")
        }:
            raise SystemExit("Invalid fraud label mapping")
        for cid, flags in manual.items():
            if cid in labels and flags != labels[cid]:
                raise SystemExit("Conflicting fraud labels")
            labels[cid] = flags
    if any(
        not isinstance(v, list) or any(f not in FLAGS for f in v)
        for v in labels.values()
    ):
        raise SystemExit("Invalid fraud flag labels")
    rows = []
    with httpx.Client(timeout=30, trust_env=False) as client:
        for item in index:
            cid = item["claim_id"]
            names = item["files"]
            if not names or any(
                Path(s).name != s or s in ("..", ".", "") or "/" in s or chr(92) in s
                for s in [cid, *names]
            ):
                raise SystemExit("Unexpected path in pack")
            body = {
                "claim_id": cid,
                "policy_number": item["policy_number"],
                "network": args.network == "true",
                "files": [
                    "http://127.0.0.1:18761/"
                    + quote(cid, safe="")
                    + "/"
                    + quote(f, safe="")
                    for f in names
                ],
            }
            row = {"claim": cid, "labeled": cid in gold}
            try:
                result, t = evaluate(
                    client, "http://127.0.0.1:18080", body, legacy=args.legacy
                )
                row.update(
                    seconds=round(t, 2),
                    decision=result["decision"],
                    flags=result["fraud_flags"],
                )
                if cid in gold:
                    ref = gold[cid]
                    row.update(
                        match=result["decision"] == ref["decision"],
                        error_inr=float(
                            abs(
                                Decimal(str(result["payable_amount"]))
                                - Decimal(str(ref["payable_amount"]))
                            )
                        ),
                        miss=[
                            k for k in FIELDS if not same(result["fields"][k], ref[k])
                        ],
                    )
            except (
                httpx.HTTPError,
                ValueError,
                TimeoutError,
                KeyError,
                TypeError,
            ) as exc:
                row = {
                    "claim": cid,
                    "labeled": cid in gold,
                    "failure": type(exc).__name__,
                }
            if cid in gold:
                row["expected_decision"] = gold[cid]["decision"]
                row["gold_conflict"] = cid in inconsistent
            if cid in labels:
                row["expected_flags"] = labels[cid]
            rows.append(row)
            if args.output:
                save_reports(args.output, rows)
            print("Processed", len(rows), flush=True)
            if len(rows) >= 3 and all("failure" in r for r in rows[-3:]):
                # Early stopping saves work but must not inflate reported accuracy.
                for skipped in index[len(rows) :]:
                    key = skipped["claim_id"]
                    absent = {
                        "claim": key,
                        "labeled": key in gold,
                        "failure": "not_attempted",
                    }
                    if key in gold:
                        absent["expected_decision"] = gold[key]["decision"]
                        absent["gold_conflict"] = key in inconsistent
                    if key in labels:
                        absent["expected_flags"] = labels[key]
                    rows.append(absent)
                break
    if args.output:
        save_reports(args.output, rows)
    report = summary(rows)
    print(json.dumps(report, indent=2))
    if report["failed"] or len(rows) != args.count:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
