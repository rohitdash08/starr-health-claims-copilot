from benchmark import same, summary


def test_count_failed_claim():
    rows = [
        {
            "labeled": True,
            "seconds": 2,
            "miss": ["diagnosis"],
            "match": True,
            "error_inr": 10,
        },
        {"labeled": True, "failure": "timeout"},
    ]
    report = summary(rows)
    assert report["failed"] == 1
    assert report["decision_accuracy_including_failures"] == 0.5
    assert report["micro_f1"] == 8 / 15
    assert report["mae_inr_valid_only"] == 10
    assert report["latency_seconds"]["95"] == 2


def test_no_false_success():
    assert summary([{"labeled": True, "failure": "failed"}])["micro_f1"] == 0
    assert summary([])["decision_accuracy_including_failures"] is None
    assert same("  Test  Name", "test name")
    assert not same(100, 101)


def test_decision_mismatch_and_failure_are_visible():
    rows = [
        {
            "labeled": True,
            "expected_decision": "approve",
            "decision": "partial",
            "seconds": 1,
            "miss": [],
            "match": False,
            "error_inr": 0,
        },
        {"labeled": True, "expected_decision": "approve", "failure": "TimeoutError"},
        {"labeled": False, "decision": "query", "seconds": 1},
    ]
    assert summary(rows)["expected_to_actual"] == {
        "approve": {"partial": 1, "failed": 1}
    }


def test_fraud_metrics_missing_labels_and_failures():
    from benchmark import fraud_metrics

    assert fraud_metrics([])["micro"]["f1"] is None
    report = fraud_metrics(
        [
            {"flags": ["duplicate_bill"]},
            {"expected_flags": [], "flags": ["total_mismatch"]},
            {"expected_flags": ["duplicate_bill"], "flags": ["duplicate_bill"]},
            {"expected_flags": ["impossible_dates"], "failure": "timeout"},
        ]
    )
    assert report["labeled_claims"] == 3
    assert report["failed_labeled"] == 1
    assert report["micro"] == {
        "tp": 1,
        "fp": 1,
        "fn": 1,
        "precision": 0.5,
        "recall": 0.5,
        "f1": 0.5,
    }
    assert report["per_flag"]["impossible_dates"]["recall"] == 0


def test_contradictory_label_never_rewrites_score():
    from benchmark import conflicting_label

    assert conflicting_label(
        {"decision": "approve", "total_billed": 500, "payable_amount": 490}
    )
    assert not conflicting_label(
        {"decision": "query", "total_billed": 500, "payable_amount": 490}
    )
    rows = [
        {
            "labeled": True,
            "gold_conflict": True,
            "seconds": 2,
            "expected_decision": "approve",
            "decision": "partial",
            "error_inr": 0,
            "match": False,
            "miss": [],
        },
        {
            "labeled": True,
            "seconds": 1,
            "expected_decision": "partial",
            "decision": "partial",
            "error_inr": 0,
            "match": True,
            "miss": [],
        },
        {"labeled": True, "expected_decision": "partial", "failure": "not_attempted"},
    ]
    result = summary(rows)
    assert result["decision_accuracy_including_failures"] == 1 / 3
    assert result["gold_definition_conflicts"] == 1
    assert result["decision_mismatches_at_exact_amount"] == 1
    assert result["submitted"] == 2 and result["not_attempted"] == 1


def test_ready_type_contract():
    import pytest
    from check_ready import validate

    result = {
        "decision": "partial",
        "payable_amount": 35000,
        "fields": {
            "patient_name": "Synthetic Patient",
            "diagnosis": "Pneumonia",
            "admission_date": "2027-01-01",
            "discharge_date": "2027-01-03",
            "total_billed": 50000,
        },
        "fraud_flags": [],
    }
    payload = {"status": "ready", "result": result}
    assert validate(payload, legacy=True) == result
    with pytest.raises(ValueError):
        validate(payload)
    for kind in ("inpatient", "daycare"):
        result["claim_type"] = kind
        assert validate(payload) == result
    result["claim_type"] = "other"
    with pytest.raises(ValueError):
        validate(payload)
