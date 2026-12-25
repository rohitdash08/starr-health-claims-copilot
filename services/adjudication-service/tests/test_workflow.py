from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from test_assessment import fixture, repeated_documents

from adjudication_service.workflow import run_review, verify_result


def test_baseline_and_audit() -> None:
    data, terms = fixture()
    result = run_review(data, terms, "secret")
    assert result["result"]["decision"] == "partial"
    assert result["result"]["payable_amount"] == 22000
    log = result["workflow"]
    assert log["outcome"] == "checked"
    assert [s["step"] for s in log["steps"]] == [
        "evidence",
        "date_consistency",
        "rules_and_fraud",
        "verify_decision",
    ]
    assert "Test Person" not in str(log) and "secret" not in str(log)


def test_recover_secondary_name_once() -> None:
    data, terms = fixture()
    raw = {"field": "patient_name", "value": "2 Test Person"}
    data.documents["pages"][0]["fields"].append(raw)
    out = run_review(data, terms, "key")
    assert out["workflow"]["corrections"] == 1
    assert out["result"]["decision"] == "partial"
    assert data.documents["pages"][0]["fields"][-1] == raw
    data.documents["issues"] = ["verify_ocr_amount"]
    assert run_review(data, terms, "key")["result"]["decision"] == "query"


@pytest.mark.parametrize(
    "flag",
    ["duplicate_bill", "impossible_dates", "name_age_mismatch", "total_mismatch"],
)
def test_investigate(flag: str) -> None:
    data, terms = fixture()
    if flag == "duplicate_bill":
        data, terms = repeated_documents()
        data.documents["issues"].append("cross_claim_bill_invoice")
    elif flag == "impossible_dates":
        data.policy["DateOfBirth"] = "2030-01-01"
    elif flag == "name_age_mismatch":
        data.policy["MemberName"] = "Another Member"
    else:
        data.documents["pages"][0]["fields"][0]["value"] = "29000"
    out = run_review(data, terms, "key")
    assert out["result"]["decision"] == "query"
    assert flag in out["result"]["fraud_flags"]


@pytest.mark.parametrize(
    "hold", ["verify_ledger", "verify_citation", "verify_decision"]
)
def test_independent_checks(hold: str) -> None:
    data, terms = fixture()
    out = run_review(data, terms, "key")
    if hold == "verify_ledger":
        out["ledger"][0]["payable"] += 1
    elif hold == "verify_citation":
        out["citations"][0]["quote"] = "different"
    else:
        out["result"]["decision"] = "approve"
    assert hold in verify_result(out, terms)


def test_timeout_no_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    data, terms = fixture()
    terms.model_enabled = True
    calls = []

    def timeout(url: str, **kwargs: Any) -> None:
        calls.append(url)
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(httpx, "get", timeout)
    out = run_review(data, terms, "key")
    assert len(calls) == 1
    assert out["reasoning"]["state"] == "unavailable"
    assert out["result"]["decision"] == "partial"


def test_concurrent_claims_do_not_share_flags() -> None:
    def run(index: int) -> str:
        data, terms = fixture()
        if index % 2:
            data.documents["issues"] = ["cross_claim_bill_pixels"]
        return str(run_review(data, terms, "key")["result"]["decision"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(run, range(20))) == ["partial", "query"] * 10


@pytest.mark.parametrize(
    "issue",
    ["verify_invoice_collision", "verify_bill_similarity", "cross_claim_bill_content"],
)
def test_bill_investigation_preserves_evidence(issue: str) -> None:
    data, terms = fixture()
    data.documents["issues"] = [issue]
    result = run_review(data, terms, "key")
    assert result["result"]["decision"] == "query"
    assert result["result"]["payable_amount"] == 22000
    if issue.startswith("verify"):
        assert issue in result["reasons"]
        assert not result["result"]["fraud_flags"]
    else:
        assert result["result"]["fraud_flags"] == ["duplicate_bill"]


@pytest.mark.parametrize(
    "label", ["Operating room", "Operation theatre", "O.T. charges"]
)
def test_theatre_is_not_a_second_room(label: str) -> None:
    data, terms = fixture()
    data.documents["pages"][0]["items"][1]["label"] = label
    out = run_review(data, terms, "key")
    assert out["result"]["decision"] == "partial"
    assert out["result"]["payable_amount"] == 22000
    assert out["ledger"][1]["clauses"] == ["4.2"]


@pytest.mark.parametrize(
    ("label", "expected"), [("Non-ICU room", 22000), ("Intensive care unit", 28000)]
)
def test_room_classification(label: str, expected: int) -> None:
    data, terms = fixture()
    bill = data.documents["pages"][0]
    bill["items"][0]["label"] = label
    bill["lines"][0]["text"] = "Room: " + label + " x 2"
    assert run_review(data, terms, "key")["result"]["payable_amount"] == expected


def test_age_conflict_at_boundary_requires_review_without_fraud() -> None:
    data, terms = fixture()
    data.documents["pages"].append(
        dict(kind="id", fields=[dict(field="age", value="61")])
    )
    out = run_review(data, terms, "key")
    assert "verify_copay_age" in out["reasons"]
    assert out["result"]["decision"] == "query"
    assert not out["result"]["fraud_flags"]


def test_uncertain_accident_exemption() -> None:
    data, terms = fixture()
    data.policy["FirstPolicyStartDate"] = "2025-12-31"
    data.documents["pages"][1]["fields"][2]["value"] = "Non-accidental injury"
    out = run_review(data, terms, "key")
    assert out["result"]["decision"] == "query"
    assert "verify_accident_exception" in out["reasons"]


def test_ledger_rechecks_billed_amount_without_trusting_flags() -> None:
    data, terms = fixture()
    out = run_review(data, terms, "key")
    out["ledger"][0]["billed"] += 100
    assert "verify_bill_total" in verify_result(out, terms)


@pytest.mark.parametrize("status", ["provisional", None, "unknown"])
def test_incomplete_evidence_never_approved_even_if_totals_balance(
    status: str | None,
) -> None:
    data, terms = fixture()
    bill = data.documents["pages"][0]
    bill["items"].pop()
    bill["fields"][0]["value"] = "28000"
    terms.normal = 2
    bill["reconciliation"] = status
    assert run_review(data, terms, "key")["result"]["decision"] == "query"


@pytest.mark.parametrize(
    "name, count", [("Ms. Test Person", 1), ("Mr Test Pearson", 0)]
)
def test_prefix_requires_exact_agreement(name: str, count: int) -> None:
    data, terms = fixture()
    field = {"field": "patient_name", "value": name}
    data.documents["pages"][0]["fields"].append(field)
    out = run_review(data, terms, "key")
    assert out["workflow"]["corrections"] == count
    assert out["result"]["decision"] == ("partial" if count else "query")
    assert field["value"] == name


@pytest.mark.parametrize("fee", [250, 650, 3000])
def test_only_exclusions_pay_eligible(fee: int) -> None:
    data, terms = fixture()
    terms.normal = 2
    bill = data.documents["pages"][0]
    bill["items"][-1]["amount"] = fee
    bill["fields"][0]["value"] = str(28000 + fee)
    out = run_review(data, terms, "secret")
    assert out["result"]["decision"] == "approve"
    assert out["result"]["payable_amount"] == 28000
    assert out["ledger"][-1]["payable"] == 0
    data.documents["issues"] = ["verify_ocr_amount"]
    assert run_review(data, terms, "secret")["result"]["decision"] == "query"
