"""OCR with line-level provenance for review, never automated settlement."""

import csv
import hashlib
import io
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from PIL import Image

Record = dict[str, Any]


def lines(image: Image.Image, psm: str = "6") -> list[Record]:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", psm, "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        timeout=40,
        check=True,
        env={
            **{
                key: os.environ[key]
                for key in (
                    "PATH",
                    "TESSDATA_PREFIX",
                    "SYSTEMROOT",
                    "TEMP",
                    "TMP",
                    "LANG",
                )
                if key in os.environ
            },
            "OMP_THREAD_LIMIT": "1",
        },
    ).stdout
    groups: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for word in csv.DictReader(
        io.StringIO(data.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if word["level"] == "5" and word["text"].strip():
            key = tuple(word[x] for x in ("block_num", "par_num", "line_num"))
            groups.setdefault(key, []).append(word)
    result: list[Record] = []
    for words in groups.values():
        x = min(int(w["left"]) for w in words)
        y = min(int(w["top"]) for w in words)
        right = max(int(w["left"]) + int(w["width"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        result.append(
            {
                "text": " ".join(w["text"] for w in words),
                "box": [
                    x / image.width,
                    y / image.height,
                    right / image.width,
                    bottom / image.height,
                ],
                "confidence": min(float(w["conf"]) for w in words),
            }
        )
    return result


def classify(text: str) -> str:
    # An explicit summary heading outweighs an incidental invoice reference.
    if re.search(r"^\s*discharge summary\s*$", text, re.I | re.M) and not re.search(
        r"final bill|(?:particulars|description).*amount", text, re.I
    ):
        return "discharge"
    for kind, pattern in [
        ("bill", r"final bill|invoice|bill no\b|particulars.*amount"),
        ("discharge", r"discharge summary|date of admission"),
        ("id", r"member\s*:|sum insured|\bdob\b"),
        ("prescription", r"\brx\b|\bmbbs\b|\btab\b|prescription"),
    ]:
        if re.search(pattern, text, re.IGNORECASE):
            return kind
    return "other"


FIELDS = {
    "patient_name": (
        r"(?:patient(?: name)?|member|name)"
        r"\s*[:.-]\s*(.+?)(?:\s+collected\b.*)?$"
    ),
    "admission_date": (
        r"(?:admitted|date of admission|admission date)"
        r"\s*[:.-]?\s*(\d{4}-\d\d-\d\d)\b"
    ),
    "discharge_date": (
        r"(?:discharged|date of discharge|discharge date)"
        r"\s*[:.-]?\s*(\d{4}-\d\d-\d\d)\b"
    ),
    "diagnosis": r"diagnosis\s*[:.-]\s*(.+)",
}
MONEY = r"((?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d\d)+,\d{3}|\d+)\.\d{2})$"


def extract(rows: list[Record]) -> Record:
    kind = classify("\n".join(row["text"] for row in rows))
    fields: list[Record] = []
    items: list[Record] = []
    table = False
    uncertain = False
    for i, row in enumerate(rows):
        text = row["text"].strip()
        for key, pattern in FIELDS.items():
            if match := re.match(pattern, text, re.IGNORECASE):
                value = match[1].strip()
                if key.endswith("_date"):
                    try:
                        date.fromisoformat(value)
                    except ValueError:
                        continue
                fields.append({"field": key, "value": value, "line": i})
        if match := re.match(
            r"age(?:\s*/\s*sex)?\s*[:.-]\s*(\d{1,3})\b", text, re.IGNORECASE
        ):
            if 0 <= int(match[1]) <= 125:
                fields.append({"field": "age", "value": str(int(match[1])), "line": i})
        if kind != "bill":
            continue
        if re.search(r"particulars|description.*amount", text, re.IGNORECASE):
            table = True
            continue
        if re.match(r"^(grand\s+)?total\b", text, re.IGNORECASE):
            table = False
            if match := re.fullmatch(
                r"(?:grand\s+)?total[ :|]*(?:(?:rs\.?|inr|₹)\s*)?" + MONEY,
                text,
                re.IGNORECASE,
            ):
                fields.append(
                    {
                        "field": "total_billed",
                        "value": match[1].replace(",", ""),
                        "line": i,
                    }
                )
        elif table and (match := re.fullmatch(r"(.+?)\s+" + MONEY, text)):
            items.append(
                {
                    "label": match[1].strip(" :|"),
                    "amount": match[2].replace(",", ""),
                    "line": i,
                }
            )
        elif table and any(c.isdigit() for c in text):
            uncertain = True
    totals = [Decimal(f["value"]) for f in fields if f["field"] == "total_billed"]
    check = "unknown"
    if items and len(totals) == 1 and not uncertain:
        check = (
            "balanced"
            if sum(Decimal(item["amount"]) for item in items) == totals[0]
            else "review"
        )
    return {
        "kind": kind,
        "fields": fields,
        "items": items,
        "reconciliation": check,
        "lines": rows,
    }


REQUIRED = set(FIELDS) | {"total_billed"}
TOTAL = re.compile(
    r"^[ _:|;,.]*(?:grand\s+)?total\b[ :|;,]*(?:(?:rs\.?|inr|₹)\s*)?(.*)$",
    re.IGNORECASE,
)
INVOICE = re.compile(
    r"(?:bill|invoice)\s*(?:no\.?|number)?\s*[:#]\s*([A-Z0-9][A-Z0-9/-]{4,})\s*$",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Repair label noise and comma spacing only. Never infer digits."""
    match = TOTAL.fullmatch(text)
    if match:
        value = re.sub(r"\s*,\s*", ",", match[1])
        value = re.sub(r"^[.']\s+(?=[0-9])", "", value)
        if re.fullmatch(MONEY, value):
            return "TOTAL " + value
    text = re.sub(r"^diagnosis;\s+", "Diagnosis: ", text, flags=re.IGNORECASE)
    return re.sub(r"^[ _:|;,.]+(?=diagnosis\s*[:.-])", "", text, flags=re.IGNORECASE)


def analyze(rows: list[Record]) -> Record:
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


def missing(pages: list[Record]) -> list[str]:
    return sorted(REQUIRED - {f["field"] for p in pages for f in p["fields"]})


def review(claims: dict[str, list[Record]]) -> dict[str, set[str]]:
    """Evidence flags for manual review only. Never adjudicate or settle."""
    reasons: dict[str, set[str]] = {key: set() for key in claims}
    seen: dict[tuple[str, str], list[str]] = defaultdict(list)
    for key, pages in claims.items():
        values: dict[str, set[str]] = defaultdict(set)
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


def recognize(image: Image.Image, ordinal: int, page: int) -> Record:
    """Use a second layout only for missing totals. Preserve both OCR sources."""
    primary = lines(image)
    result = analyze(primary)
    if result["kind"] == "bill" and not any(
        f["field"] == "total_billed" for f in result["fields"]
    ):
        secondary = lines(image, "4")
        candidates = [
            row
            for row in secondary
            if re.fullmatch(r"TOTAL " + MONEY, normalize(row["text"]))
        ]
        if len(candidates) == 1:
            # Never insert a missing monetary value from line-item arithmetic.
            result = analyze([*primary, dict(candidates[0], psm=4)])
            result["issues"] = sorted(set(result["issues"]) | {"verify_printed_total"})
        result["alternative_lines"] = secondary
    if result["kind"] == "bill" and result["reconciliation"] == "review":
        verify_amounts(image, result)
    result.update(
        ordinal=ordinal,
        page=page,
        digest=hashlib.sha256(str(image.size).encode() + image.tobytes()).hexdigest(),
    )
    return result


def verify_amounts(image: Image.Image, result: Record) -> None:
    """Require two matching reads, one printed total and one isolated difference."""
    original = result["items"]
    totals = [
        Decimal(f["value"]) for f in result["fields"] if f["field"] == "total_billed"
    ]
    if len(totals) != 1 or len(original) < 2:
        return
    reads = []
    for factor in (0.7, 0.85):
        small = image.resize(
            (max(1, int(image.width * factor)), max(1, int(image.height * factor)))
        )
        other = analyze(lines(small))
        if other["kind"] != "bill" or len(other["items"]) != len(original):
            return
        if any(
            Decimal(f["value"]) != totals[0]
            for f in other["fields"]
            if f["field"] == "total_billed"
        ):
            return
        reads.append(other)
    if not any(x["reconciliation"] == "balanced" for x in reads):
        return
    differences = []
    for item, first, second in zip(
        original, reads[0]["items"], reads[1]["items"], strict=True
    ):
        row = result["lines"][item["line"]]
        alternatives = [
            r["lines"][it["line"]] for r, it in zip(reads, (first, second), strict=True)
        ]
        if any(
            it["label"].casefold() != item["label"].casefold() for it in (first, second)
        ):
            return
        if any(
            abs(sum(a["box"][1::2]) - sum(row["box"][1::2])) > 0.02
            for a in alternatives
        ):
            return
        if Decimal(first["amount"]) != Decimal(second["amount"]):
            return
        if Decimal(item["amount"]) != Decimal(first["amount"]):
            if any(
                a["confidence"] < 80 or a["confidence"] <= row["confidence"]
                for a in alternatives
            ):
                return
            differences.append((item, first["amount"], alternatives))
    if len(differences) == 1:
        target, value, evidence = differences[0]
        result["amount_review"] = dict(
            line=target["line"],
            original=target["amount"],
            candidate=value,
            reads=evidence,
        )
        target["amount"] = value
        result["reconciliation"] = "provisional"
        result["issues"] = sorted(
            (set(result["issues"]) - {"check_bill_review"}) | {"verify_ocr_amount"}
        )
