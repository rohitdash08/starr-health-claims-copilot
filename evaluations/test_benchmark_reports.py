import json

from benchmark import save_reports


def test_only_metrics_persist(tmp_path):
    row = {
        "claim": "private-id",
        "labeled": True,
        "seconds": 1.25,
        "decision": "query",
        "expected_decision": "query",
        "match": True,
        "error_inr": 0,
        "miss": ["diagnosis"],
        "flags": ["total_mismatch"],
        "expected_flags": ["total_mismatch"],
        "patient_name": "private-name",
    }
    save_reports(tmp_path, [row])
    save_reports(tmp_path, [row, {"labeled": True, "failure": "not_attempted"}])
    summary = json.loads((tmp_path / "summary.json").read_bytes())
    assert summary["exact_payable_matches"] == 1
    assert summary["field_f1"]["diagnosis"] == 0
    assert summary["fraud"]["micro"]["f1"] == 1
    assert summary["failed"] == 1
    assert all("private" not in p.read_text() for p in tmp_path.iterdir())
    assert len((tmp_path / "claim-level-results.csv").read_text().splitlines()) == 3
