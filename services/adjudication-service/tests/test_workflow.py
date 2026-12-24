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
