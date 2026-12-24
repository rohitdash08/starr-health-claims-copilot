from unittest.mock import patch

import pytest
from PIL import Image

from document_service.ocr import Record, verify_amounts


def bill(value: str, confidence: int) -> Record:
    return dict(
        fields=[dict(field="total_billed", value="100")],
        lines=[dict(text="Charge " + value, confidence=confidence, box=[0, 0, 1, 0.1])],
        items=[
            dict(label="Charge", amount=value, line=0),
            dict(label="Other", amount="30", line=0),
        ],
        reconciliation="balanced" if value == "70" else "review",
        issues=["check_bill_review"],
        kind="bill",
    )


@pytest.mark.parametrize(
    ("value", "confidence", "expected"),
    [("70", 92, True), ("71", 92, False), ("70", 50, False)],
)
def test_reads(value: str, confidence: int, expected: bool) -> None:
    source = bill("79", 61)
    with (
        patch("document_service.ocr.lines", return_value=[]),
        patch(
            "document_service.ocr.analyze",
            side_effect=[bill("70", 91), bill(value, confidence)],
        ),
    ):
        verify_amounts(Image.new("L", (100, 100)), source)
    assert source["lines"][0]["text"] == "Charge 79"
    assert source["items"][0]["amount"] == ("70" if expected else "79")
    assert ("verify_ocr_amount" in source["issues"]) == expected
