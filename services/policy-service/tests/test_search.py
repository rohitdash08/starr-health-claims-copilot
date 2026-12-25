import os
from unittest.mock import MagicMock

import httpx
import psycopg
import pytest
from fastapi import HTTPException

from policy_service import search as s
from policy_service.wording import LIMITS, wording


@pytest.mark.parametrize("vector", [[0.0] * 384, [1.0] * 383, [float("nan")] * 384])
def test_invalid_vector(monkeypatch: pytest.MonkeyPatch, vector: list[float]) -> None:
    mock = MagicMock()
    mock.return_value.json.return_value = {"embeddings": [vector]}
    monkeypatch.setattr(httpx, "post", mock)
    with pytest.raises(ValueError):
        s.embed(["test"])


def test_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTAKE_KEY", "secret")
    for plan, key in [("SMART", "bad"), ("UNKNOWN", "secret"), ("SENIOR", "secret")]:
        with pytest.raises(HTTPException):
            s.search(s.Search(plan=plan, version="unknown", question="gloves"), key)


@pytest.mark.skipif(
    os.getenv("IQ_TEST_VECTOR") != "1", reason="isolated pgvector database required"
)
def test_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTAKE_KEY", "secret")

    def embed(texts: list[str]) -> list[str]:
        return [
            str([int("gloves" in t), int("gloves" not in t)] + [0] * 382) for t in texts
        ]

    monkeypatch.setattr(s, "embed", embed)
    assert s.index() == s.index() == 36
    for plan in LIMITS:
        refs = s.search(
            s.Search(plan=plan, version="starr-v1.1", question="gloves"), "secret"
        )
        assert [r["clause"] for r in refs] == ["5.1"]
        assert refs[0]["plan"] == plan


def test_deduction_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTAKE_KEY", "test")
    for plan in LIMITS:
        quotes = wording(plan, "test", "none")["quotes"]
        assert "medicines" in quotes["2.1"]
        assert "nursing charges" in quotes["4.2"]
        assert "not reduced" in quotes["4.2"]
        assert "Cataract" in quotes["4.3"]


def test_exact_term_survives_semantic_top_three(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTAKE_KEY", "secret")
    conn = MagicMock()
    db = conn.return_value.__enter__.return_value
    monkeypatch.setattr(psycopg, "connect", conn)
    monkeypatch.setattr(s, "embed", lambda texts: ["[1]"])
    for plan in LIMITS:
        meta = wording(plan, "secret", "none")
        rows = [
            (code, quote, 0.9 if code != "5.1" else 0.01)
            for code, quote in meta["quotes"].items()
        ]
        db.execute.return_value.fetchall.return_value = [
            ("4.1", "gloves altered", 1.0),
            *rows,
        ]
        hits = s.search(
            s.Search(plan=plan, version=meta["version"], question="gloves"), "secret"
        )
        assert len(hits) == 3
        assert hits[0]["clause"] == "5.1"
        assert db.execute.call_args.args[1][1:] == (plan, meta["version"], s.MODEL)
