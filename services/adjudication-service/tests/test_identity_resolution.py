import pytest

from adjudication_service.assessment import resolve


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("  Dr.  ＡNA  Silva ", ""),
        ("Ann Silva", "verify_spelling"),
        ("A Silva", "name_age_mismatch"),
        ("Silva Ana", "name_age_mismatch"),
        ("Mira Jones", "name_age_mismatch"),
    ],
)
def test_names(name: str, expected: str) -> None:
    issues: set[str] = set()
    flags: set[str] = set()
    resolve(
        [dict(kind="id", fields=[dict(field="patient_name", value=name)])],
        {"MemberName": "Ana Silva"},
        issues,
        flags,
    )
    assert (flags | issues) & {"verify_spelling", "name_age_mismatch"} == (
        {expected} if expected else set()
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("name", "signal"),
    [
        ("  DR. Ｔest    Person ", ""),
        ("T Person", "name_age_mismatch"),
        ("Person Test", "name_age_mismatch"),
        ("Test Persan", "verify_spelling"),
        ("Other Patient", "name_age_mismatch"),
    ],
)
def test_path_parity(reverse: bool, name: str, signal: str) -> None:
    from test_assessment import fixture

    from adjudication_service.workflow import run_review

    data, terms = fixture()
    data.documents["pages"][0]["fields"].append(
        {"field": "patient_name", "value": name}
    )
    if reverse:
        data.documents["pages"].reverse()
    initial = run_review(data, terms, "key")
    data.documents["officer_refresh"] = True
    refreshed = run_review(data, terms, "key")
    assert initial["result"] == refreshed["result"]
    assert initial["reasons"] == ([signal] if signal else [])


def test_low_confidence_requires_independent_support() -> None:
    from test_assessment import fixture

    from adjudication_service.workflow import run_review

    data, terms = fixture()
    page = data.documents["pages"][1]
    page["lines"] = [{"text": "Patient", "confidence": 28}]
    page["fields"][-1]["line"] = 0
    assert "verify_spelling" in run_review(data, terms, "key")["reasons"]
    data.documents["pages"].append(
        {
            "kind": "id",
            "fields": [{"field": "patient_name", "value": "Test Person", "line": 0}],
            "lines": [{"text": "Patient", "confidence": 98}],
        }
    )
    assert "verify_spelling" not in run_review(data, terms, "key")["reasons"]


def test_room_price_multiplier_is_not_day_count() -> None:
    from test_assessment import fixture

    from adjudication_service.assessment import assess

    data, terms = fixture()
    line = data.documents["pages"][0]["lines"][0]
    line["text"] = "Room: Single 2 days x 7,000.00/day"
    assert "verify_room_days" not in assess(data, terms)["reasons"]
    line["text"] = "Room: Single 3 days x 7,000.00/day"
    assert "verify_room_days" in assess(data, terms)["reasons"]
