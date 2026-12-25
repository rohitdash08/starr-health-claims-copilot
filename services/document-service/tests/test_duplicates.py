"""Optional OCR test uses only a disposable empty database and generated images."""

import hashlib
import os
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from PIL import Image, ImageDraw, ImageFont

from document_service.duplicates import compare, keys
from document_service.evidence import collect
from document_service.ocr import analyze


def bill(
    hospital: str = "River Clinic",
    patient: str = "Test Person",
    number: str = "RX/22991",
) -> dict[str, Any]:
    lines = [
        f"Hospital: {hospital}",
        "FINAL BILL",
        f"Invoice No: {number}",
        f"Patient: {patient}",
        "Admission Date: 2026-01-01",
        "Particulars     Amount",
        "Room rent   500.00",
        "Nursing   250.00",
        "Pharmacy   300.00",
        "TOTAL 1050.00",
    ]
    page = analyze([dict(text=line, confidence=96, box=[0, 0, 1, 1]) for line in lines])
    page["digest"] = "a" * 64
    return page


def test_distinct_issuer_and_uncertain_issuer() -> None:
    prior = bill()
    assert (
        compare(bill("West Hospital"), prior, "invoice") == "verify_invoice_collision"
    )
    other = bill("West Hospital", "Another Member")
    other["lines"][0]["confidence"] = 12
    assert compare(other, prior, "invoice") == "verify_invoice_collision"
    assert compare(other, prior, "pixels") == "cross_claim_bill_pixels"


def test_invoice_with_changed_amount_or_patient() -> None:
    changed = bill(patient="Other Member")
    changed["fields"][-1]["value"] = "10000.00"
    assert compare(changed, bill(), "invoice") == "cross_claim_bill_invoice"


def test_content_fingerprint_is_conservative() -> None:
    prior = bill()
    assert prior["invoices"][0]["number"] == "RX/22991"
    other = bill(number="ZZ/89013")
    other["items"].reverse()
    assert any(k == "content_v1" for k, _ in keys(prior) & keys(other))
    assert compare(other, prior, "content_v1") == "verify_bill_similarity"
    for key in ("patient_name", "total_billed", "admission_date"):
        weak = bill()
        weak["fields"] = [f for f in weak["fields"] if f["field"] != key]
        assert not any(k == "content_v1" for k, _ in keys(weak))
    assert not any(
        k == "content_v1" for k, _ in keys(prior) & keys(bill(patient="Other Member"))
    )


def test_real_reencoded_bill() -> None:
    dsn = os.getenv("M4_TEST_DSN")
    if not dsn:
        pytest.skip("Set M4_TEST_DSN to a new disposable claimiq_m4_test database")
    with psycopg.connect(dsn, autocommit=True) as db:
        assert db.info.dbname == "claimiq_m4_test"
        with db.transaction(force_rollback=True):
            db.execute("CREATE SCHEMA app")
            db.execute(
                (
                    Path(__file__).parents[1] / "src/document_service/intake.sql"
                ).read_text(encoding="utf8")
            )

            def process(
                fmt: str,
                hospital: str = "River Clinic",
                number: str = "RX/22991",
                sample: bool = False,
            ) -> set[str]:
                image = Image.new("RGB", (1400, 850), "white")
                text = "\n".join(
                    row["text"] for row in bill(hospital, number=number)["lines"]
                )
                ImageDraw.Draw(image).multiline_text(
                    (60, 55),
                    text,
                    font=ImageFont.truetype(
                        os.getenv("M4_TEST_FONT", "DejaVuSans.ttf"), 42
                    ),
                    fill="black",
                    spacing=20,
                )
                buf = BytesIO()
                image.save(buf, fmt, quality=94)
                data = buf.getvalue()
                job = uuid4()
                db.execute(
                    "INSERT INTO app.eval_document VALUES (%s,0,%s,%s,1,%s)",
                    (job, hashlib.sha256(data).hexdigest(), fmt.lower(), data),
                )
                if sample:
                    db.execute(
                        "UPDATE app.eval_document SET sample=true WHERE job=%s", (job,)
                    )
                out = collect(db, job)
                assert collect(db, job) == out
                if fmt == "PNG" and not sample:
                    token = uuid4()
                    fresh = collect(db, job, fresh=token)
                    assert fresh["revision"] != out["revision"]
                    assert fresh["pages"] == out["pages"]
                    assert collect(db, job, fresh=token) == fresh
                    assert collect(db, job) == out
                return set(out["issues"])

            assert not any(i.startswith("cross_claim") for i in process("PNG"))
            assert not any(
                i.startswith("cross_claim") for i in process("PNG", sample=True)
            )
            assert "cross_claim_bill_pixels" in process("PNG", sample=True)
            jpeg = process("JPEG")
            assert "cross_claim_bill_pixels" not in jpeg
            assert "cross_claim_bill_invoice" in jpeg
            assert "cross_claim_bill_content" in jpeg
            assert "cross_claim_bill_pixels" in process("PNG")
            collision = process("PNG", "West Hospital")
            assert "verify_invoice_collision" in collision
            assert not any(i.startswith("cross_claim") for i in collision)


def test_sample_keys_never_contaminate_evaluation() -> None:
    from document_service.duplicates import scoped_keys

    sample = scoped_keys(bill(), True)
    live = scoped_keys(bill(), False)
    assert live == keys(bill())
    assert sample and live and sample.isdisjoint(live)
