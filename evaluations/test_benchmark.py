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
        dict(
            labeled=True,
            expected_decision="approve",
            decision="partial",
            seconds=1,
            miss=[],
            match=False,
            error_inr=0,
        ),
        dict(labeled=True, expected_decision="approve", failure="TimeoutError"),
        dict(labeled=False, decision="query", seconds=1),
    ]
    assert summary(rows)["expected_to_actual"] == {
        "approve": {"partial": 1, "failed": 1}
    }
