# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0", "pypdfium2==5.13.0"]
# ///
"""Local synthetic-pack audit. Only --inspect prints sensitive evidence."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from baseline import FIELDS, MONEY, extract, images, lines

REQUIRED = set(FIELDS) | {"total_billed"}
TOTAL = re.compile(
    r"^[ _:|;,.]*(?:grand\s+)?total\b[ :|;,]*(?:rs\.?\s*|₹\s*)?(.*)$", re.IGNORECASE
)
INVOICE = re.compile(
    r"bill\s*(?:no\.?|number)\s*[:#]\s*([A-Z0-9][A-Z0-9/-]{4,})\s*$", re.IGNORECASE
)


def normalize(text):
    """Repair label noise and comma spacing only. Never infer digits."""
    match = TOTAL.fullmatch(text)
    if match:
        value = re.sub(r"\s*,\s*", ",", match[1])
        value = re.sub(r"^[.']\s+(?=[0-9])", "", value)
        if re.fullmatch(MONEY, value):
            return "TOTAL " + value
    text = re.sub(r"^diagnosis;\s+", "Diagnosis: ", text, flags=re.IGNORECASE)
    return re.sub(r"^[ _:|;,.]+(?=diagnosis\s*[:.-])", "", text, flags=re.IGNORECASE)


def analyze(rows):
    normalized = [dict(row, text=normalize(row["text"])) for row in rows]
    result = extract(normalized)
    result["lines"] = rows
    result["changes"] = [
        {"line": i, "parsed_as": new["text"]}
        for i, (old, new) in enumerate(zip(rows, normalized, strict=True))
        if old != new
    ]
    result["invoices"] = []
    issues = set()
    for field in result["fields"]:
        if field["field"] == "diagnosis" and re.search(
            r"\([A-Z][OI][0-9]", field["value"]
        ):
            issues.add("verify_diagnosis_code")
    if any(
        f["field"] == "total_billed" and rows[f["line"]]["confidence"] < 60
        for f in result["fields"]
    ):
        issues.add("verify_printed_total")
    if not rows:
        issues.add("unreadable_page")
    if result["kind"] == "bill":
        for i, row in enumerate(rows):
            if match := INVOICE.fullmatch(row["text"].strip()):
                result["invoices"].append({"line": i, "number": match[1].upper()})
        if result["reconciliation"] != "balanced":
            issues.add("check_bill_" + result["reconciliation"])
        if len(result["invoices"]) != 1:
            issues.add("check_invoice_number")
    for entry in result["fields"] + result["items"] + result["invoices"]:
        if rows[entry["line"]]["confidence"] < 60:
            issues.add("low_ocr_confidence")
    result["issues"] = sorted(issues)
    return result


def missing(pages):
    return sorted(REQUIRED - {f["field"] for p in pages for f in p["fields"]})


def review(claims):
    """Evidence flags for manual review only. Never adjudicate or settle."""
    reasons = {key: set() for key in claims}
    seen = defaultdict(list)
    for key, pages in claims.items():
        values = defaultdict(set)
        if missing(pages):
            reasons[key].add("missing_fields")
        for page in pages:
            reasons[key].update(set(page["issues"]) - {"low_ocr_confidence"})
            for field in page["fields"]:
                value = " ".join(field["value"].casefold().split())
                if field["field"] == "patient_name":
                    value = value.strip(" |;:")
                values[field["field"]].add(value)
            if page["kind"] == "bill":
                seen["pixels", page["digest"]].append(key)
                for number in {item["number"] for item in page["invoices"]}:
                    seen["invoice", number].append(key)
        for name, options in values.items():
            if len(options) > 1:
                reasons[key].add("conflict_" + name)
        if any(
            end < start
            for start in values["admission_date"]
            for end in values["discharge_date"]
        ):
            reasons[key].add("check_dates")
    for (method, _), owners in seen.items():
        for key, count in Counter(owners).items():
            if count > 1:
                reasons[key].add("repeated_bill_" + method)
            if len(set(owners)) > 1:
                reasons[key].add("cross_claim_bill_" + method)
    return reasons


def audit(index, read, inspect):
    claims = {}
    counts = Counter()
    for claim in index:
        key = claim["claim_id"]
        pages = []
        before = []
        for name in claim["files"]:
            for n, (rows, digest) in enumerate(read(key, name), 1):
                before.append(extract(rows))
                page = analyze(rows)
                page.update(file=name, page=n, digest=digest)
                pages.append(page)
                counts["pages"] += 1
                if page["kind"] == "bill":
                    counts[page["reconciliation"]] += 1
        claims[key] = pages
        if not pages:
            raise ValueError(f"No pages for {key}")
        if not set(missing(pages)) <= set(missing(before)):
            raise RuntimeError(f"Lost previously extracted field in {key}")
        counts["claims"] += 1
        counts["baseline_complete"] += int(not missing(before))
        counts["complete"] += int(not missing(pages))
        counts["present"] += len(REQUIRED) - len(missing(pages))
        print(key, "before", missing(before), "after", missing(pages), flush=True)
        if key in inspect:
            print(
                json.dumps(
                    {"claim": key, "before_missing": missing(before), "pages": pages},
                    indent=2,
                )
            )
    reasons = review(claims)
    for key, pages in claims.items():
        if any("low_ocr_confidence" in p["issues"] for p in pages):
            counts["confidence_warning"] += 1
        if reasons[key]:
            counts["needs_review"] += 1
            print(key, "missing", missing(pages), "inspect", sorted(reasons[key]))
    print(dict(counts))
    return claims


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument(
        "--inspect",
        nargs="+",
        default=[],
        help="Print raw evidence locally for selected IDs",
    )
    parser.add_argument(
        "--all", action="store_true", help="Include all claims for cross-claim checks"
    )
    args = parser.parse_args()
    index = json.loads((args.pack / "claims_index.json").read_text(encoding="utf-8"))
    if set(args.inspect) - {c["claim_id"] for c in index}:
        parser.error("Unknown claim ID")
    if not args.all:
        index = (
            [c for c in index if c["claim_id"] in args.inspect]
            if args.inspect
            else index[:1]
        )
        print("Subset only. Cross-claim checks cover selected IDs only.")

    def read(key, name):
        for image in images(args.pack / "claims" / key / name):
            digest = hashlib.sha256(
                str(image.size).encode() + image.tobytes()
            ).hexdigest()
            yield lines(image), digest

    audit(index, read, args.inspect)


if __name__ == "__main__":
    main()
