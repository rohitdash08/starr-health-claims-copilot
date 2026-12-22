# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0", "pypdfium2==5.13.0"]
# ///
"""Offline OCR benchmark for trusted synthetic fixtures. Never prints claim text."""

import argparse
import csv
import io
import json
import os
import re
import subprocess
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdf
from PIL import Image, ImageOps


def images(path):
    if path.suffix.lower() == ".pdf":
        with pdf.PdfDocument(path) as doc:
            for page in doc:
                bitmap = page.render(scale=min(2.5, 2000 / max(page.get_size())))
                try:
                    yield bitmap.to_pil().convert("L")
                finally:
                    bitmap.close()
                    page.close()
    else:
        with Image.open(path) as image:
            yield ImageOps.exif_transpose(image).convert("L")


def lines(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        timeout=40,
        check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    ).stdout
    groups = {}
    for word in csv.DictReader(
        io.StringIO(data.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if word["level"] == "5" and word["text"].strip():
            key = tuple(word[x] for x in ("block_num", "par_num", "line_num"))
            groups.setdefault(key, []).append(word)
    result = []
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


def classify(text):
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
    "patient_name": r"(?:patient(?: name)?|member|name)\s*[:.-]\s*(.+?)(?:\s+collected\b.*)?$",
    "admission_date": r"(?:admitted|date of admission|admission date)\s*[:.-]?\s*(\d{4}-\d\d-\d\d)\b",
    "discharge_date": r"(?:discharged|date of discharge|discharge date)\s*[:.-]?\s*(\d{4}-\d\d-\d\d)\b",
    "diagnosis": r"diagnosis\s*[:.-]\s*(.+)",
}
MONEY = r"((?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})$"


def extract(rows):
    kind = classify("\n".join(row["text"] for row in rows))
    fields = []
    items = []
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
        if kind != "bill":
            continue
        if re.search(r"particulars|description.*amount", text, re.IGNORECASE):
            table = True
            continue
        if re.match(r"^(grand\s+)?total\b", text, re.IGNORECASE):
            table = False
            if match := re.fullmatch(
                r"(?:grand\s+)?total[ :|]*(?:rs\.?\s*)?" + MONEY, text, re.IGNORECASE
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pack", type=Path)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    index = json.loads((args.pack / "claims_index.json").read_text(encoding="utf8"))
    counts = Counter()
    errors = 0
    for claim in index if args.all else index[:1]:
        pages = []
        for ordinal, name in enumerate(claim["files"]):
            try:
                for page, image in enumerate(
                    images(args.pack / "claims" / claim["claim_id"] / name), 1
                ):
                    result = extract(lines(image))
                    pages.append(dict(result, ordinal=ordinal, page=page))
                    counts[result["kind"]] += 1
                    if result["kind"] == "bill":
                        counts[result["reconciliation"]] += 1
            except (OSError, subprocess.SubprocessError, pdf.PdfiumError) as exc:
                errors += 1
                print(claim["claim_id"], ordinal, type(exc).__name__, flush=True)
        found = {f["field"] for p in pages for f in p["fields"]}
        missing = sorted((set(FIELDS) | {"total_billed"}) - found)
        counts["all_five_present"] += int(not missing)
        print(claim["claim_id"], len(pages), "pages, missing", missing, flush=True)
    print(dict(counts), "file errors", errors)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
