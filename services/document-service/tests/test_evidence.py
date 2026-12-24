import asyncio
import base64
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from PIL import Image

from document_service.evidence import Upload, decode_files, render
from document_service.main import create_app
from document_service.ocr import Record, analyze, recognize, review


def sample() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (120, 140), "white").save(buf, format="PNG")
    return buf.getvalue()


def rows(*labels: str) -> list[Record]:
    return [{"text": s, "box": [0.1, 0.2, 0.7, 0.3], "confidence": 93} for s in labels]


def test_decode_and_render() -> None:
    buf = sample()
    data = Upload(files=[base64.b64encode(buf).decode()])
    docs = decode_files(data)
    assert docs[0][1:] == ("png", 1, buf)
    assert render(buf, 1).size == (120, 140)
    with pytest.raises(ValueError):
        render(buf, 2)


@pytest.mark.parametrize("text", ["bad!", "Zm9v"])
def test_bad_base64_or_content(text: str) -> None:
    with pytest.raises((OSError, ValueError)):
        decode_files(Upload(files=[text]))


def test_line_evidence() -> None:
    page = analyze(
        rows(
            "Invoice",
            "Age / Sex: 46 / F",
            "Particulars Amount",
            "Nursing 100.50",
            "TOTAL ; 1 , 100.50",
        )
    )
    assert page["fields"][0]["value"] == "46"
    assert page["fields"][1]["value"] == "1100.50"
    assert page["lines"][4]["text"] == "TOTAL ; 1 , 100.50"
    assert page["reconciliation"] == "review"


def test_rescan_uses_secondary_evidence() -> None:
    with patch(
        "document_service.ocr.lines",
        side_effect=[rows("Invoice", "TOTAL 1O0.00"), rows("TOTAL 100.00")],
    ):
        result = recognize(render(sample(), 1), 0, 1)
    assert result["fields"][0]["value"] == "100.00"
    assert result["lines"][1]["text"] == "TOTAL 1O0.00"
    assert result["lines"][2]["psm"] == 4
    assert "verify_printed_total" in result["issues"]


def test_ambiguous_secondary_reading() -> None:
    with patch(
        "document_service.ocr.lines",
        side_effect=[rows("Invoice"), rows("TOTAL 100.00", "TOTAL 900.00")],
    ):
        result = recognize(render(sample(), 1), 0, 1)
    assert not result["fields"]
    assert result["reconciliation"] == "unknown"


def test_duplicate_scope() -> None:
    a = analyze(rows("Invoice", "Bill No: TEST/22/001"))
    a["digest"] = "x"
    b = dict(a, digest="y")
    flags = review({"one": [a, a], "two": [b]})
    assert "repeated_bill_pixels" in flags["one"]
    assert "cross_claim_bill_invoice" in flags["two"]
    assert "cross_claim_bill_pixels" not in flags["two"]


def test_access_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        job = uuid4()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://local"
        ) as client:
            assert (await client.post(f"/internal/extract/{job}")).status_code == 404
            assert (await client.get(f"/internal/page/{job}/0/1")).status_code == 404
            reply = await client.post(
                f"/internal/upload/{job}", json={"files": ["YQ=="]}
            )
            assert reply.status_code == 404
            client.headers["X-Intake-Key"] = "test"
            reply = await client.post(
                f"/internal/upload/{job}", json={"files": ["YQ=="]}
            )
            assert reply.status_code == 422

    monkeypatch.setenv("INTAKE_KEY", "test")
    asyncio.run(run())
