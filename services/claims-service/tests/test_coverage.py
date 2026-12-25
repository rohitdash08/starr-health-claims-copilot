from typing import Any

import pytest

from claims_service.coverage import eligible_in_full


@pytest.mark.parametrize(
    "change",
    [
        "clean",
        "hold",
        "fraud",
        "missing",
        "copay",
        "gap",
        "zero",
        "bad",
        "room",
        "nocite",
    ],
)
def test_coverage(change: str) -> None:
    a: dict[str, Any] = dict(
        result=dict(
            decision="partial",
            fields=dict(total_billed=100),
            payable_amount=90,
            fraud_flags=[],
        ),
        reasons=[],
        citations=[dict(clause="5.1", quote="Excluded", page=1)],
        ledger=[
            dict(billed=90, payable=90, clauses=["2.1"]),
            dict(billed=10, payable=0, clauses=["5.1"]),
        ],
    )
    if change == "hold":
        a["reasons"] = ["verify_spelling"]
    if change == "fraud":
        a["result"]["fraud_flags"] = ["duplicate_bill"]
    if change == "missing":
        a["ledger"] = []
    if change == "copay":
        a["ledger"][0]["clauses"].append("6.1")
    if change == "gap":
        a["result"]["fields"]["total_billed"] = 110
    if change == "zero":
        a["result"]["payable_amount"] = 0
    if change == "bad":
        a["ledger"][0]["billed"] = "NaN"
    if change == "room":
        a["ledger"][1]["clauses"] = ["4.1"]
    if change == "nocite":
        a["citations"] = []
    assert eligible_in_full(a) == (change == "clean")
    assert a["result"]["decision"] == "partial"
