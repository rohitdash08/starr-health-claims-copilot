from typing import Any

from claims_service.desk import spelling_only


def test_name_check() -> None:
    a: dict[str, Any] = dict(
        result=dict(
            decision="query",
            fields=dict(total_billed=100),
            payable_amount=90,
            fraud_flags=[],
        ),
        reasons=["verify_spelling"],
        citations=[dict(clause="5.1", quote="Excluded", page=1)],
        ledger=[
            dict(billed=90, payable=90, clauses=["2.1"]),
            dict(billed=10, payable=0, clauses=["5.1"]),
        ],
    )
    assert spelling_only(a)
    assert a["result"]["decision"] == "query"
    a["result"]["fraud_flags"] = ["duplicate_bill"]
    assert not spelling_only(a)
    a["result"]["fraud_flags"] = []
    a["reasons"].append("verify_room")
    assert not spelling_only(a)
