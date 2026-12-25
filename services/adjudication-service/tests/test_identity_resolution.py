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
        officer_refresh=True,
    )
    assert (flags | issues) & {"verify_spelling", "name_age_mismatch"} == (
        {expected} if expected else set()
    )
