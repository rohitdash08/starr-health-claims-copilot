import json
from runpy import run_path

from benchmark_cleanup import ROOT
from benchmark_run import Run

audit = run_path(str(ROOT / "deploy/audit_run.py"))["audit"]


def test_ordinal_audit_and_redaction():
    ref = {"clause": "4.3", "quote": "private", "version": "v1"}
    rows = [
        (
            "ready",
            ["verify_spelling"],
            [ref],
            "review",
            "ocr",
            {"state": "unavailable", "clause": "4.3", "error": "quote_mismatch"},
            {},
        ),
        (
            "ready",
            [],
            [dict(ref, model="qwen", explanation="private")],
            "review",
            "ocr",
            {"state": "explained"},
            {},
        ),
    ]
    result = audit(rows, 2, True)
    assert result["verified"] == 1 and result["applicable"] == 2
    assert result["failed_conditions"] == ["missing_attributed_explanation"]
    assert result["claims"][0]["missing"] == [
        {"clause": "4.3", "components": ["model", "explanation"]}
    ]
    assert "private" not in json.dumps(result)


def test_failed_audit_persisted(tmp_path):
    run = Run.__new__(Run)
    run.directory = tmp_path
    run.project = "test"
    run.metadata = {}
    output = json.dumps(audit([], 1, True)).encode()
    run.record_audit(output)
    for name in ["execution.log", "run-metadata.json"]:
        assert "count_mismatch" in (tmp_path / name).read_text()
        assert "no_applicable_explanations" in (tmp_path / name).read_text()
