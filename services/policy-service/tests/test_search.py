import os
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from policy_service import search as s
from policy_service.wording import LIMITS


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
