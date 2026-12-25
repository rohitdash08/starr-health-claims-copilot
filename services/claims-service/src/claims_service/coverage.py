"""Read-only coverage view. Never authorizes a payment or changes the core decision."""

from decimal import Decimal, InvalidOperation
from typing import Any


def eligible_in_full(a: dict[str, Any] | None) -> bool:
    if not a:
        return False
    try:
        r = a["result"]
        if (
            r["decision"] not in {"partial", "approve"}
            or a["reasons"]
            or r["fraud_flags"]
        ):
            return False
        if not any(
            c["clause"] == "5.1" and c["quote"].strip() and c["page"]
            for c in a["citations"]
        ):
            return False
        billed = paid = Decimal(0)
        for line in a["ledger"]:
            b, p = Decimal(str(line["billed"])), Decimal(str(line["payable"]))
            if not b.is_finite() or not p.is_finite() or b <= 0 or not line["clauses"]:
                return False
            if line["clauses"] == ["5.1"]:
                if p != 0:
                    return False
            elif b != p or not set(line["clauses"]) <= {"2.1", "4.1", "4.2"}:
                return False
            billed += b
            paid += p
        return (
            0 < paid < billed
            and paid == Decimal(str(r["payable_amount"]))
            and billed == Decimal(str(r["fields"]["total_billed"]))
        )
    except (InvalidOperation, KeyError, TypeError, AttributeError):
        return False
