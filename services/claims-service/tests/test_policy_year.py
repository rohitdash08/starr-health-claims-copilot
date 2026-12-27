from claims_service.assess import network_evidence
from claims_service.intake import ready_result


def test_legacy_projection() -> None:
    old = {"fields": {"admission_date": "2026-01-01", "discharge_date": "2026-01-01"}}
    assert ready_result(old)["claim_type"] == "daycare"
    assert "claim_type" not in old
    assert ready_result({"fields": {}})["claim_type"] == "inpatient"


def test_network_precedence() -> None:
    docs = {
        "pages": [
            {
                "kind": "bill",
                "lines": [{"text": "Network hospital: Yes", "confidence": 97}],
            }
        ]
    }
    assert network_evidence({}, {}, None, None)[0] is None
    assert network_evidence({"network": None}, docs, None, None)[0] is True
    assert network_evidence({"network": False}, docs, None, None)[0] is False
    correction = {"request": {"network": False}}
    value, source = network_evidence({"network": True}, docs, None, correction)
    assert value is False
    prior = {"policy_rules": {"network": value, "network_source": source}}
    assert network_evidence({"network": True}, docs, prior, None)[0] is False
