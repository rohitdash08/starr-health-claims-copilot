"""Cross-claim bill matching. Only anonymous reason codes leave this service."""

import hashlib
import json
import re
from uuid import UUID

import psycopg

from .ocr import Record


def normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def single(page: Record, key: str) -> str:
    values = {normalized(f["value"]) for f in page["fields"] if f["field"] == key}
    return next(iter(values)) if len(values) == 1 else ""


def issuer(page: Record) -> str:
    names = set()
    for row in page["lines"][:8]:
        match = re.fullmatch(
            r"(?:hospital|provider|facility)(?: name)?\s*:\s*(.{3,100})",
            row["text"].strip(),
            re.I,
        )
        if match and row.get("confidence", 0) >= 80:
            names.add(normalized(match[1]))
    return next(iter(names)) if len(names) == 1 else ""


def keys(page: Record) -> set[tuple[str, str]]:
    result = {("pixels", page["digest"])}
    for item in page["invoices"]:
        result.add(("invoice", hashlib.sha256(item["number"].encode()).hexdigest()))
    # Independent of the image encoding and invoice text. Require several anchors.
    name = single(page, "patient_name")
    start = single(page, "admission_date")
    total = single(page, "total_billed")
    items = sorted((normalized(i["label"]), str(i["amount"])) for i in page["items"])
    if (
        len(name.split()) >= 2
        and start
        and total
        and len(items) >= 3
        and page["reconciliation"] == "balanced"
    ):
        data = json.dumps([name, start, total, items], separators=(",", ":"))
        result.add(("content_v1", hashlib.sha256(data.encode()).hexdigest()))
    return result


def compare(page: Record, prior: Record, method: str) -> str:
    if method == "pixels":
        return "cross_claim_bill_pixels"
    left, right = issuer(page), issuer(prior)
    if method == "content_v1":
        if left and right and left != right:
            return "verify_bill_similarity"
        a, b = ({i["number"] for i in p["invoices"]} for p in (page, prior))
        if a and b and a.isdisjoint(b):
            return "verify_bill_similarity"
        return "cross_claim_bill_content"

    def agrees(field: str) -> bool:
        value = single(page, field)
        return bool(value and value == single(prior, field))

    same_patient = agrees("patient_name")
    if left and right and left != right:
        return "verify_invoice_collision"
    if (left and left == right) or (
        same_patient and (agrees("total_billed") or agrees("admission_date"))
    ):
        return "cross_claim_bill_invoice"
    return "verify_invoice_collision"


def scoped_keys(page: Record, sample: bool) -> set[tuple[str, str]]:
    return {
        ("sample:" + method if sample else method, digest)
        for method, digest in keys(page)
    }


def investigate(
    db: psycopg.Connection, job: UUID, page: Record, sample: bool = False
) -> set[str]:
    signals = set()
    for method, value in sorted(scoped_keys(page, sample)):
        rows = db.execute(
            """SELECT o.evidence FROM app.eval_bill_key k
            JOIN app.eval_ocr o USING(job,ordinal,page,revision)
            WHERE k.method=%s AND k.fingerprint=%s AND k.job<>%s
            ORDER BY k.job,k.ordinal,k.page,k.revision LIMIT 21""",
            (method, value, job),
        ).fetchall()
        if len(rows) > 20:
            signals.add("verify_bill_similarity")
        for (prior,) in rows[:20]:
            signals.add(compare(page, prior, method.removeprefix("sample:")))
    return signals
