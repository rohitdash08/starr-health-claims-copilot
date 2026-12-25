from document_service.ocr import extract


def test_indian_grouping_and_description_table() -> None:
    rows = [
        dict(text=t)
        for t in [
            "FINAL BILL",
            "Description Amount",
            "Implants 1,20,000.25",
            "Pharmacy 100.50",
            "Grand Total INR 1,20,100.75",
        ]
    ]
    result = extract(rows)
    assert result["reconciliation"] == "balanced"
    assert len(result["items"]) == 2
    rows[-1]["text"] = "TOTAL 1,20,101.75"
    assert extract(rows)["reconciliation"] == "review"
    rows[2]["text"] = "Implants 1,2,000.25"
    assert extract(rows)["reconciliation"] == "unknown"


def test_summary_referencing_invoice() -> None:
    assert (
        extract([dict(text="Discharge Summary"), dict(text="Invoice reference")])[
            "kind"
        ]
        == "discharge"
    )
