from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from adjudication_service.assessment import Submission, Terms, assess
from adjudication_service.main import create_app


def fixture() -> tuple[Submission, Terms]:
    terms = Terms(
        plan="SMART",
        version="test",
        source="smart.pdf",
        page=1,
        unit="percent",
        normal=1,
        icu=2,
        cataract=40000,
        copay=10,
        age=61,
        quotes={
            c: "verified text"
            for c in "1.1 1.3 2.1 3.1 3.2 4.1 4.2 4.3 5.1 5.2 6.1 7.4".split()
        },
    )
    policy = dict(
        Plan="SMART",
        MemberName="Test Person",
        DateOfBirth="1965-01-02",
        SumInsured=500000,
        FirstPolicyStartDate="2023-01-01",
    )
    items = [
        {"label": name, "amount": amount, "line": i}
        for i, (name, amount) in enumerate(
            [
                ("Room rent", 14000),
                ("Nursing charges", 7000),
                ("Diagnostics", 7000),
                ("Gloves", 100),
            ]
        )
    ]
    bill = dict(
        kind="bill",
        lines=[{"text": "Room: Single x 2"}],
        fields=[{"field": "total_billed", "value": "28100"}],
        items=items,
        reconciliation="balanced",
    )
    summary = dict(
        kind="discharge",
        fields=[
            {"field": "admission_date", "value": "2026-01-01"},
            {"field": "discharge_date", "value": "2026-01-03"},
            {"field": "diagnosis", "value": "Pneumonia"},
            {"field": "patient_name", "value": "Test Person"},
        ],
    )
    return Submission(
        policy=policy, network=True, documents={"pages": [bill, summary]}
    ), terms


def test_room() -> None:
    data, terms = fixture()
    result = assess(data, terms)
    assert result["result"]["payable_amount"] == 22000
    assert [r["payable"] for r in result["ledger"]] == [10000, 5000, 7000, 0]
    assert result["result"]["decision"] == "partial"
    assert {c["clause"] for c in result["citations"]} == {"2.1", "4.1", "4.2", "5.1"}


def test_copay_and_sublimit() -> None:
    data, terms = fixture()
    data.policy["DateOfBirth"] = "1965-01-01"
    data.documents["pages"][1]["fields"][2]["value"] = "Cataract"
    terms.cataract = 15000
    result = assess(data, terms)
    assert result["result"]["payable_amount"] == 13500
    assert sum(Decimal(str(r["payable"])) for r in result["ledger"]) == 13500
    assert result["ledger"][0]["clauses"] == ["4.1", "4.3", "6.1"]


@pytest.mark.parametrize(
    ("first", "diagnosis", "expected"),
    [
        ("2025-12-03", "Pneumonia", "reject"),
        ("2025-12-02", "Pneumonia", "partial"),
        ("2025-12-03", "Accident", "partial"),
        ("2024-01-02", "Cataract", "reject"),
        ("2024-01-01", "Cataract", "partial"),
    ],
)
def test_boundary(first: str, diagnosis: str, expected: str) -> None:
    data, terms = fixture()
    data.policy["FirstPolicyStartDate"] = first
    data.documents["pages"][1]["fields"][2]["value"] = diagnosis
    assert assess(data, terms)["result"]["decision"] == expected


def test_conflicts_before_reject() -> None:
    data, terms = fixture()
    data.policy["FirstPolicyStartDate"] = "2025-12-31"
    data.documents["issues"] = ["cross_claim_bill_invoice"]
    data.documents["pages"][0]["fields"][0]["value"] = "38100"
    data.documents["pages"][1]["fields"][1]["value"] = "2025-12-31"
    data.documents["pages"][1]["fields"].append({"field": "age", "value": "23"})
    result = assess(data, terms)["result"]
    assert result["decision"] == "query"
    assert result["fraud_flags"] == [
        "duplicate_bill",
        "impossible_dates",
        "name_age_mismatch",
        "total_mismatch",
    ]


def test_approval() -> None:
    data, terms = fixture()
    bill = data.documents["pages"][0]
    bill["items"].pop()
    bill["fields"][0]["value"] = "28000"
    terms.normal = 2
    assert assess(data, terms)["result"]["decision"] == "approve"


def test_http(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(create_app())
    data, terms = fixture()
    monkeypatch.setenv("INTAKE_KEY", "test")

    def mock(url: str, **kwargs: Any) -> httpx.Response:
        assert url.endswith("/internal/wording/SMART")
        return httpx.Response(
            200, json=terms.model_dump(), request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx, "get", mock)
    assert client.post("/internal/assess", json=data.model_dump()).status_code == 404
    headers = {"X-Intake-Key": "test"}
    response = client.post("/internal/assess", json=data.model_dump(), headers=headers)
    assert response.json()["result"]["payable_amount"] == 22000
    data.policy = {}
    response = client.post("/internal/assess", json=data.model_dump(), headers=headers)
    assert response.json()["result"]["decision"] == "query"


def test_provisional_amount_requires_officer() -> None:
    data, terms = fixture()
    data.documents["issues"] = ["verify_ocr_amount"]
    output = assess(data, terms)
    assert output["result"]["decision"] == "query"
    assert "verify_ocr_amount" in output["reasons"]
    assert "total_mismatch" not in output["result"]["fraud_flags"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Example illness (J18.9)", "Example illness"),
        ("Example (A90)", "Example"),
        ("Condition (bilateral)", "Condition (bilateral)"),
        (
            "Condition (J18.9) following accident",
            "Condition (J18.9) following accident",
        ),
        ("(J18.9)", "(J18.9)"),
    ],
)
def test_diagnosis_description(raw: str, expected: str) -> None:
    from adjudication_service.assessment import diagnosis_label

    assert diagnosis_label(raw) == expected


def test_corroborated_name_keeps_original_evidence() -> None:
    from adjudication_service.assessment import resolve

    raw = "3 Sample Name ,"
    pages: list[dict[str, Any]] = [
        {"kind": "discharge", "fields": [{"field": "patient_name", "value": raw}]}
    ]
    assert resolve(pages, {}, set(), set())["patient_name"] == raw
    pages.append(
        {"kind": "bill", "fields": [{"field": "patient_name", "value": "Sample Name"}]}
    )
    assert resolve(pages, {}, set(), set())["patient_name"] == "Sample Name"
    assert pages[0]["fields"][0]["value"] == raw


def repeated_documents() -> tuple[Submission, Terms]:
    from copy import deepcopy

    data, terms = fixture()
    page = data.documents["pages"][0]
    page.update(digest="a" * 64, ordinal=0, page=1)
    duplicate = deepcopy(page)
    duplicate["ordinal"] = 2
    data.documents["pages"].append(duplicate)
    data.documents["issues"] = ["repeated_bill_invoice", "repeated_bill_pixels"]
    return data, terms


def test_exact_copies_keep_both_sources_and_one_ledger() -> None:
    data, terms = repeated_documents()
    out = assess(data, terms)
    assert out["result"]["decision"] == "partial"
    assert out["result"]["fraud_flags"] == []
    assert out["result"]["payable_amount"] == 22000
    assert len(out["ledger"]) == 4
    assert len(data.documents["pages"]) == 3
    assert out["evidence_notes"] == ["identical_bill_copies_counted_once"]


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "changed",
        "ocr",
        "cross_claim_bill_pixels",
        "cross_claim_bill_invoice",
    ],
)
def test_duplicate_hold_survives_uncertainty(fault: str) -> None:
    data, terms = repeated_documents()
    second = data.documents["pages"][-1]
    if fault == "missing":
        del second["digest"]
    elif fault == "changed":
        second["digest"] = "b" * 64
    elif fault == "ocr":
        second["items"][0]["amount"] = 999
    else:
        data.documents["issues"].append(fault)
    out = assess(data, terms)
    assert out["result"]["decision"] == "query"
    assert "duplicate_bill" in out["result"]["fraud_flags"]


def test_identical_pages_never_clear_other_holds() -> None:
    data, terms = repeated_documents()
    data.documents["issues"].append("verify_ocr_amount")
    out = assess(data, terms)
    assert out["result"]["decision"] == "query"
    assert "verify_ocr_amount" in out["reasons"]


@pytest.mark.parametrize(
    "mode", ["success", "timeout", "wrong_quote", "wrong_plan", "wrong_clause"]
)
def test_reasoning_is_bounded(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    from copy import deepcopy

    from adjudication_service.assessment import explain_assessment

    data, terms = fixture()
    terms.model_enabled = True
    output = assess(data, terms)
    before = deepcopy(output)

    def fake(url: str, **kwargs: Any) -> httpx.Response:
        assert "Test Person" not in str(kwargs)
        code = kwargs["params"]["clause"]
        assert code in {r["clause"] for r in output["citations"]}
        if mode == "timeout":
            raise httpx.ReadTimeout("timeout")
        payload = terms.model_dump()
        payload.update(
            explanation_clause=code, model="local", explanation="Example only"
        )
        if mode == "wrong_quote":
            payload["quotes"][code] = "invented"
        if mode == "wrong_plan":
            payload["plan"] = "OTHER"
        if mode == "wrong_clause":
            payload["explanation_clause"] = "9.9"
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake)
    explain_assessment(output, terms, "http://policy", "secret")
    assert output["result"] == before["result"]
    assert output["ledger"] == before["ledger"]
    assert sum("explanation" in r for r in output["citations"]) == int(
        mode == "success"
    )


@pytest.mark.parametrize(
    ("other_kind", "member", "review"),
    [
        ("bill", "Test Person", False),
        ("discharge", "Test Person", True),
        ("id", "Another Member", True),
        ("bill", "", True),
    ],
)
def test_numbered_name_needs_independent_confirmation(
    other_kind: str, member: str, review: bool
) -> None:
    data, terms = fixture()
    data.policy["MemberName"] = member
    pages = data.documents["pages"]
    pages[1]["fields"][-1]["value"] = "3 Test Person ,"
    fields = [{"field": "patient_name", "value": "Test Person"}]
    if other_kind == "bill":
        pages[0]["fields"].extend(fields)
    else:
        pages.append({"kind": other_kind, "fields": fields})
    result = assess(data, terms)
    assert (result["result"]["decision"] == "query") == review
    assert pages[1]["fields"][-1]["value"] == "3 Test Person ,"
    if member == "Another Member":
        assert "name_age_mismatch" in result["result"]["fraud_flags"]


def test_numbered_name_keeps_conflicting_id() -> None:
    data, terms = fixture()
    pages = data.documents["pages"]
    pages[1]["fields"][-1]["value"] = "3 Test Person ,"
    pages[0]["fields"].append({"field": "patient_name", "value": "Test Person"})
    pages.append(
        {"kind": "id", "fields": [{"field": "patient_name", "value": "Other Member"}]}
    )
    result = assess(data, terms)["result"]
    assert result["decision"] == "query"
    assert "name_age_mismatch" in result["fraud_flags"]


def test_officer_confirmation_does_not_release_independent_holds() -> None:
    data, terms = fixture()
    data.documents.update(
        officer_refresh=True,
        confirmed_fields=["patient_name", "total_billed"],
        prior_flags=["total_mismatch", "duplicate_bill", "name_age_mismatch"],
        issues=["verify_ocr_amount"],
    )
    data.documents["pages"][0]["fields"].append(
        {"field": "patient_name", "value": "Dr. TEST  Person"}
    )
    output = assess(data, terms)
    assert output["result"]["decision"] == "query"
    assert set(output["result"]["fraud_flags"]) == {"total_mismatch", "duplicate_bill"}
    assert "verify_ocr_amount" in output["reasons"]
    assert "verify_spelling" not in output["reasons"]


def test_officer_refresh_preserves_age_conflict() -> None:
    data, terms = fixture()
    data.documents.update(officer_refresh=True, confirmed_fields=["patient_name"])
    data.documents["pages"][1]["fields"].append({"field": "age", "value": "28"})
    assert "name_age_mismatch" in assess(data, terms)["result"]["fraud_flags"]


@pytest.mark.parametrize(
    "label", ["ICU nursing charges", "Intensive care unit doctor visits"]
)
def test_icu_services_are_not_rooms(label: str) -> None:
    data, terms = fixture()
    bill = data.documents["pages"][0]
    bill["items"][0]["label"] = "ICU room rent"
    bill["items"][0]["amount"] = "24000.00"
    bill["items"][1]["label"] = label
    bill["items"][1]["amount"] = "7000.01"
    bill["fields"][0]["value"] = "38100.01"
    out = assess(data, terms)
    assert out["ledger"][1]["clauses"] == ["4.2"]
    assert out["result"]["payable_amount"] == 32833.34
    assert sum(Decimal(str(r["payable"])) for r in out["ledger"]) == Decimal("32833.34")
    assert out["result"]["decision"] == "partial"


def test_unclassified_amount_still_requires_review() -> None:
    data, terms = fixture()
    bill = data.documents["pages"][0]
    bill["items"][1]["label"] = "Service package"
    assert "unclassified_item" in assess(data, terms)["reasons"]
    bill["fields"][0]["value"] = "28100.01"
    assert "total_mismatch" in assess(data, terms)["result"]["fraud_flags"]


@pytest.mark.parametrize("plan", ["SMART", "FAMILY"])
def test_retrieval_cannot_override_deductions(
    monkeypatch: pytest.MonkeyPatch, plan: str
) -> None:
    from adjudication_service.assessment import explain_assessment

    data, terms = fixture()
    terms.model_enabled = True
    output = assess(data, terms)
    ref = next(c for c in output["citations"] if c["clause"] == "4.2")
    monkeypatch.setenv("CLAIMIQ_POLICY_SEARCH", "true")

    def search(url: str, **kwargs: Any) -> httpx.Response:
        assert "Test Person" not in str(kwargs)
        return httpx.Response(
            200, json=[{**ref, "plan": plan}], request=httpx.Request("POST", url)
        )

    def offline(*args: Any, **kwargs: Any) -> None:
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(httpx, "post", search)
    monkeypatch.setattr(httpx, "get", offline)
    explain_assessment(output, terms, "http://policy", "test")
    assert output["reasoning"]["retrieval"] == (
        "verified" if plan == "SMART" else "no_matching_clause"
    )
    assert output["result"]["payable_amount"] == 22000


def test_unresolved_replacement_preserves_other_checks() -> None:
    data, terms = fixture()
    data.documents["issues"] = ["verify_replacement", "verify_invoice_collision"]
    out = assess(data, terms)
    assert out["result"]["decision"] == "query"
    assert {"verify_replacement", "verify_invoice_collision"} <= set(out["reasons"])
    data.documents["issues"] = ["verify_invoice_collision"]
    remaining = assess(data, terms)
    assert "verify_invoice_collision" in remaining["reasons"]
    assert remaining["result"]["decision"] == "query"


def test_historical_terms_require_exact_provenance() -> None:
    from adjudication_service.assessment import historical_match

    _, terms = fixture()
    ref = dict(
        plan=terms.plan,
        version=terms.version,
        clause="5.1",
        source=terms.source,
        quote=terms.quotes["5.1"],
    )
    assert historical_match(terms, [ref])
    for key in ("plan", "version", "source", "quote", "clause"):
        assert not historical_match(terms, [{**ref, key: "changed"}])


def test_decimal_format_is_not_a_second_total() -> None:
    data, terms = fixture()
    fields = [
        f
        for page in data.documents["pages"]
        for f in page["fields"]
        if f["field"] == "total_billed"
    ]
    total = Decimal(str(fields[0]["value"]))
    fields[0]["value"] = format(total, ".2f")
    extra = {"field": "total_billed", "value": str(int(total))}
    data.documents["pages"][0]["fields"].append(extra)
    data.documents["issues"] = ["conflict_total_billed", "verify_ocr_amount"]
    result = assess(data, terms)
    assert "conflict_total_billed" not in result["reasons"]
    assert "verify_ocr_amount" in result["reasons"]
    extra["value"] = str(total + Decimal("0.01"))
    assert "conflict_total_billed" in assess(data, terms)["reasons"]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"version": "older"}, "Policy version changed"),
        ({"quote": "different"}, "Historical citation mismatch"),
        ({"source": "different"}, "Historical citation mismatch"),
    ],
)
def test_legacy_policy_replay_conflict(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str], expected: str
) -> None:
    from fastapi import HTTPException

    from adjudication_service.assessment import endpoint

    data, terms = fixture()
    monkeypatch.setenv("INTAKE_KEY", "fixture")
    data.historical_refs = [
        dict(
            plan=terms.plan,
            source=terms.source,
            version=terms.version,
            clause="4.1",
            quote=terms.quotes["4.1"],
        )
        | change
    ]

    def get(*args: Any, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200, json=terms.model_dump(), request=httpx.Request("GET", "http://fixture")
        )

    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(HTTPException) as error:
        endpoint(data, "fixture")
    assert error.value.status_code == 409 and error.value.detail == expected


def test_legacy_replay_selects_one_exact_edition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import HTTPException

    from adjudication_service.assessment import endpoint

    data, live = fixture()
    old = live.model_dump()
    old["quotes"].update({"4.1": "Old room limit", "4.2": "Old proportional rule"})
    data.historical_refs = [
        dict(
            plan=live.plan,
            version=live.version,
            source=live.source,
            page=1,
            clause=code,
            quote=old["quotes"][code],
        )
        for code in ("4.1", "4.2")
    ]
    monkeypatch.setenv("INTAKE_KEY", "fixture")

    def get(url: str, **kwargs: Any) -> httpx.Response:
        assert kwargs["params"] == {"clause": "none", "include_prior": "true"}
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={**live.model_dump(), "prior_terms": old},
        )

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr("adjudication_service.workflow.run_review", lambda *_: {})
    assert endpoint(data, "fixture")["terms_snapshot"]["quotes"] == old["quotes"]
    data.historical_refs[1]["quote"] = live.quotes["4.2"]
    with pytest.raises(HTTPException) as mixed:
        endpoint(data, "fixture")
    assert mixed.value.status_code == 409
    data.historical_refs[1]["quote"] = old["quotes"]["4.2"]
    data.terms_snapshot = live.model_dump()
    with pytest.raises(HTTPException) as mismatch:
        endpoint(data, "fixture")
    assert mismatch.value.status_code == 409
    data.terms_snapshot = {"version": live.version}
    with pytest.raises(HTTPException) as incomplete:
        endpoint(data, "fixture")
    assert incomplete.value.detail == "Invalid historical snapshot"


def amendment() -> tuple[Submission, Terms]:
    data, terms = fixture()
    data.policy["DateOfBirth"] = "1966-01-02"
    bill, summary = data.documents["pages"]
    summary["fields"][0]["value"] = "2027-01-01"
    summary["fields"][1]["value"] = "2027-01-03"
    bill["items"][0]["amount"] = 5000
    bill["items"][2]["amount"] = 38000
    bill["fields"][0]["value"] = "50100"
    return data, terms


@pytest.mark.parametrize(
    ("plan", "birthday", "network", "paid"),
    [
        ("SMART", "1966-01-02", True, 50000),
        ("SMART", "1966-01-02", False, 42500),
        ("SMART", "1966-01-01", True, 45000),
        ("SMART", "1966-01-01", False, 37500),
        ("FAMILY", "1966-01-01", False, 42500),
        ("SENIOR", "1950-01-01", True, 40000),
        ("SENIOR", "1950-01-01", False, 35000),
    ],
)
def test_m7_rates(plan: str, birthday: str, network: bool, paid: int) -> None:
    data, terms = amendment()
    data.network = network
    data.policy.update(DateOfBirth=birthday, Plan=plan)
    terms.plan = plan
    if plan != "SMART":
        terms.age = 0
        terms.copay = 20 if plan == "SENIOR" else 0
    out = assess(data, terms)
    assert out["result"]["payable_amount"] == paid
    assert out["policy_rules"]["deduction"] == 50000 - paid
    assert out["policy_rules"]["version"] == "M7"
    assert out["result"]["claim_type"] == "inpatient"
    assert out["ledger"][-1]["payable"] == 0
    if plan == "SENIOR" and not network:
        assert out["policy_rules"]["combined_rate"] == 35
        assert out["policy_rules"]["applied_rate"] == 30


@pytest.mark.parametrize(
    "procedure",
    [
        "Cataract surgery",
        "Dialysis",
        "Chemotherapy",
        "Lithotripsy for kidney stones",
        "Tonsillectomy",
        "Endoscopic procedure",
    ],
)
@pytest.mark.parametrize("marker", ["", "Day care", "DAY - CARE", "day-care"])
def test_m7_procedures(procedure: str, marker: str) -> None:
    data, terms = amendment()
    data.network = False
    bill, summary = data.documents["pages"]
    bill["items"][0]["amount"] = 15000
    bill["fields"][0]["value"] = "60100"
    summary["fields"][1]["value"] = "2027-01-02" if marker else "2027-01-01"
    summary["fields"][2]["value"] = procedure
    summary["lines"] = [{"text": marker}]
    out = assess(data, terms)
    assert out["result"]["decision"] == "partial"
    assert out["policy_rules"]["room_waived"]
    assert out["result"]["claim_type"] == "daycare"
    assert [row["pre_cap"] for row in out["ledger"]] == [15000, 7000, 38000, 0]
    assert out["result"]["payable_amount"] == (
        34000 if "Cataract" in procedure else 51000
    )
    data.policy["FirstPolicyStartDate"] = "2026-12-28"
    assert assess(data, terms)["result"]["decision"] == "reject"


def test_m7_replay() -> None:
    data, terms = amendment()
    data.network = False
    fields = data.documents["pages"][1]["fields"]
    fields[0]["value"] = "2026-12-31"
    fields[1]["value"] = "2027-01-02"
    prior = assess(data, terms)
    assert prior["result"]["payable_amount"] == 50000
    data.documents["officer_refresh"] = True
    assert assess(data, terms) == prior
    fields[0]["value"] = "2027-01-01"
    fields[1]["value"] = "2027-01-03"
    assert assess(data, terms)["result"]["payable_amount"] == 42500
    assert prior["policy_rules"]["version"] == "legacy"
    for value in ("", "invalid", "2026-12-31"):
        if value == "2026-12-31":
            fields.append(dict(field="admission_date", value="2027-01-01"))
        fields[0]["value"] = value
        out = assess(data, terms)
        assert out["policy_rules"]["version"] == "unresolved"
        assert out["result"]["decision"] == "query"


def test_m7_holds_and_rounding() -> None:
    data, terms = amendment()
    data.network = None
    bill, summary = data.documents["pages"]
    summary["fields"][1]["value"] = "2027-01-01"
    out = assess(data, terms)
    assert {"verify_hospital_network", "verify_day_care"} <= set(out["reasons"])
    assert not out["policy_rules"]["room_waived"]
    data.network = False
    summary["fields"][2]["value"] = "Dialysis"
    data.documents["issues"] = ["cross_claim_bill_pixels"]
    bill["items"][0]["amount"] = "5000.10"
    bill["fields"][0]["value"] = "50100.10"
    out = assess(data, terms)
    assert out["result"]["fraud_flags"] == ["duplicate_bill"]
    assert out["result"]["decision"] == "query"
    assert out["result"]["payable_amount"] == 42500.09
    assert sum(Decimal(str(i["payable"])) for i in out["ledger"]) == Decimal("42500.09")


def test_duration_and_source_boundaries() -> None:
    data, terms = amendment()
    bill, summary = data.documents["pages"]
    summary["fields"][1]["value"] = "2027-01-02"
    summary["fields"][2]["value"] = "Dialysis"
    bill["lines"].append({"text": "day care"})
    assert assess(data, terms)["result"]["claim_type"] == "inpatient"
    summary["lines"] = [
        {"text": "Day-care"},
        {"text": "Admission time: 23:30"},
        {"text": "Discharge time: 01:15"},
    ]
    rules = assess(data, terms)["policy_rules"]
    assert rules["room_waived"] and rules["duration_minutes"] == 105
    summary["lines"][2]["text"] = "Discharge time: 23:30"
    out = assess(data, terms)
    assert "verify_duration" in out["reasons"]
    assert not out["policy_rules"]["room_waived"]
    summary["lines"] = [{"text": "No day care"}]
    assert assess(data, terms)["result"]["decision"] == "query"
