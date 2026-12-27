"""Independent rules-only replay. No OCR, network access, model or database."""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns

from benchmark import FIELDS, same, summary

# Each bill totals 50,000. Inpatient room charge 5,000 is within all limits.
# Day cases have 15,000 room + 5,000 nursing + 30,000 diagnostics.
# SMART cataract limit 40,000. Expected payments are hand-authored.
# id, admission, discharge, diagnosis, marker, plan, age, network, type, INR, decision
CASES = [
    (
        "cross-year",
        "2026-12-31",
        "2027-01-02",
        "Pneumonia",
        "",
        "SMART",
        61,
        False,
        "inpatient",
        45000,
        "partial",
    ),
    (
        "cutoff",
        "2027-01-01",
        "2027-01-03",
        "Pneumonia",
        "",
        "SMART",
        60,
        True,
        "inpatient",
        50000,
        "approve",
    ),
    (
        "cataract",
        "2027-01-02",
        "2027-01-02",
        "Cataract surgery",
        "",
        "SMART",
        60,
        True,
        "daycare",
        40000,
        "partial",
    ),
    (
        "dialysis",
        "2027-01-03",
        "2027-01-03",
        "Dialysis",
        "",
        "SMART",
        60,
        True,
        "daycare",
        50000,
        "approve",
    ),
    (
        "chemo",
        "2027-01-04",
        "2027-01-05",
        "Chemotherapy",
        "Day-care",
        "FAMILY",
        55,
        True,
        "daycare",
        50000,
        "approve",
    ),
    (
        "smart60",
        "2027-01-05",
        "2027-01-07",
        "Pneumonia",
        "",
        "SMART",
        60,
        False,
        "inpatient",
        42500,
        "partial",
    ),
    (
        "smart61",
        "2027-01-06",
        "2027-01-08",
        "Pneumonia",
        "",
        "SMART",
        61,
        False,
        "inpatient",
        37500,
        "partial",
    ),
    (
        "family",
        "2027-01-07",
        "2027-01-09",
        "Pneumonia",
        "",
        "FAMILY",
        43,
        False,
        "inpatient",
        42500,
        "partial",
    ),
    (
        "senior",
        "2027-01-08",
        "2027-01-10",
        "Pneumonia",
        "",
        "SENIOR",
        70,
        False,
        "inpatient",
        35000,
        "partial",
    ),
    (
        "combined",
        "2027-01-09",
        "2027-01-09",
        "Cataract surgery",
        "Day care",
        "SMART",
        61,
        False,
        "daycare",
        30000,
        "partial",
    ),
    (
        "duplicate",
        "2027-01-10",
        "2027-01-10",
        "Tonsillectomy",
        "",
        "FAMILY",
        40,
        True,
        "daycare",
        50000,
        "query",
    ),
    (
        "unsupported",
        "2027-01-11",
        "2027-01-11",
        "Pneumonia",
        "",
        "SMART",
        60,
        True,
        "daycare",
        50000,
        "query",
    ),
    (
        "senior-network",
        "2027-01-12",
        "2027-01-14",
        "Pneumonia",
        "",
        "SENIOR",
        74,
        True,
        "inpatient",
        40000,
        "partial",
    ),
]
TERMS = {
    "SMART": ("percent", 1, 2, 40000, 10, 61),
    "FAMILY": ("INR", 6000, 12000, 35000, 0, 0),
    "SENIOR": ("INR", 5000, 10000, 30000, 20, 0),
}


def inputs(name, start, end, diagnosis, marker, plan, age, network):
    fields = {
        "patient_name": "Synthetic " + name,
        "admission_date": start,
        "discharge_date": end,
        "diagnosis": diagnosis,
        "total_billed": 50000,
    }
    unit, normal, icu, cataract, copay, threshold = TERMS[plan]
    terms = {
        "plan": plan,
        "version": "synthetic",
        "source": "synthetic",
        "page": 1,
        "quotes": {},
        "unit": unit,
        "normal": normal,
        "icu": icu,
        "cataract": cataract,
        "copay": copay,
        "age": threshold,
    }
    policy = {
        "Plan": plan,
        "MemberName": fields["patient_name"],
        "SumInsured": 500000,
        "FirstPolicyStartDate": "2020-01-01",
        "DateOfBirth": str(int(start[:4]) - age) + start[4:],
    }
    room = 15000 if start == end or marker else 5000
    bill = {
        "kind": "bill",
        "fields": [{"field": "total_billed", "value": "50000"}],
        "lines": [],
        "reconciliation": "balanced",
        "items": [
            {"label": "Room rent", "line": 0, "amount": room},
            {"label": "Nursing", "line": 1, "amount": 5000},
            {"label": "Diagnostics", "line": 2, "amount": 45000 - room},
        ],
    }
    discharge = {
        "kind": "discharge",
        "fields": [
            {"field": k, "value": v} for k, v in fields.items() if k != "total_billed"
        ],
        "lines": [{"text": marker}],
    }
    issues = ["cross_claim_bill_pixels"] if name == "duplicate" else []
    return (
        fields,
        {
            "network": network,
            "policy": policy,
            "documents": {"pages": [bill, discharge], "issues": issues},
        },
        terms,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tree", type=Path)
    parser.add_argument("phase", choices=["before", "after"])
    parser.add_argument("--inr-hour", type=Decimal)
    args = parser.parse_args()
    src = args.tree.resolve() / "services/adjudication-service/src"
    if not (src / "adjudication_service/assessment.py").is_file():
        parser.error("Missing adjudication source")
    sys.path.insert(0, str(src))
    from adjudication_service.assessment import Submission, Terms, assess

    rows = []
    for case in CASES:
        expected, body, terms = inputs(*case[:8])
        classification, paid, decision = case[8:]
        data, wording = Submission(**body), Terms(**terms)
        tick = perf_counter_ns()
        out = assess(data, wording)
        elapsed = perf_counter_ns() - tick
        result = out["result"]
        if ("claim_type" in result) != (args.phase == "after"):
            raise ValueError("Source tree does not match phase")
        allocated = sum(Decimal(str(i["payable"])) for i in out["ledger"])
        if allocated != Decimal(str(result["payable_amount"])):
            raise ValueError("Ledger mismatch")
        rows.append(
            {
                "claim": case[0],
                "labeled": True,
                "seconds": elapsed / 1e9,
                "decision": result["decision"],
                "expected_decision": decision,
                "match": result["decision"] == decision,
                "flags": result["fraud_flags"],
                "expected_flags": ["duplicate_bill"] if case[0] == "duplicate" else [],
                "miss": [
                    k for k in FIELDS if not same(result["fields"][k], expected[k])
                ],
                "expected_inr": paid,
                "actual_inr": result["payable_amount"],
                "error_inr": float(abs(allocated - paid)),
                "expected_type": classification,
                "actual_type": result.get("claim_type"),
            }
        )
    metrics = summary(rows)
    mean = sum(r["seconds"] for r in rows) / len(rows)
    metrics.update(
        claim_type_accuracy=sum(r["expected_type"] == r["actual_type"] for r in rows)
        / len(rows)
        if args.phase == "after"
        else None,
        stage_ms={"assess_mean": mean * 1000},
        inr_hour=str(args.inr_hour) if args.inr_hour is not None else None,
        compute_inr_per_claim=mean * float(args.inr_hour) / 3600
        if args.inr_hour is not None
        else None,
    )
    directory = Path(__file__).resolve().parents[1] / ".local-results/m7"
    directory.mkdir(exist_ok=True, parents=True)
    (directory / (args.phase + ".json")).write_text(
        json.dumps({"metrics": metrics, "cases": rows}, indent=2, allow_nan=False),
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
