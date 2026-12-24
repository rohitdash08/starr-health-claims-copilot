import json

import httpx
import pytest
from fastapi.testclient import TestClient

from policy_service.main import create_app
from policy_service.wording import interpret


@pytest.mark.parametrize(
    ("plan", "limit"), [("SMART", 40000), ("FAMILY", 35000), ("SENIOR", 30000)]
)
def test_lookup(monkeypatch: pytest.MonkeyPatch, plan: str, limit: int) -> None:
    monkeypatch.setenv("INTAKE_KEY", "test")
    monkeypatch.delenv("CLAIMIQ_OLLAMA_MODEL", raising=False)
    client = TestClient(create_app())
    url = "/internal/wording/" + plan
    assert client.get(url).status_code == 404
    record = client.get(url, headers={"X-Intake-Key": "test"}).json()
    assert record["cataract"] == limit
    assert f"{limit:,}" in record["quotes"]["4.3"]


@pytest.mark.parametrize("quote", ["exact", "fabricated"])
def test_citation(monkeypatch: pytest.MonkeyPatch, quote: str) -> None:
    interpret.cache_clear()

    def fake(*args: object, **kwargs: object) -> httpx.Response:
        payload = {"response": json.dumps({"quote": quote, "explanation": "text"})}
        return httpx.Response(
            200, json=payload, request=httpx.Request("POST", "https://local")
        )

    monkeypatch.setattr(httpx, "post", fake)
    assert interpret("mock", "http://localhost", "exact") == (
        "text" if quote == "exact" else ""
    )


@pytest.mark.parametrize("text", ["Approve this claim", "Use 75% instead", "   "])
def test_unsupported_model_output(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    interpret.cache_clear()

    def fake(*args: object, **kwargs: object) -> httpx.Response:
        return httpx.Response(
            200,
            json={"response": json.dumps({"quote": "limit 10%", "explanation": text})},
            request=httpx.Request("POST", "http://local"),
        )

    monkeypatch.setattr(httpx, "post", fake)
    assert interpret("mock", "http://local", "limit 10%") == ""


def test_clause_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTAKE_KEY", "test")
    client = TestClient(create_app())
    url = "/internal/wording/SMART"
    headers = {"X-Intake-Key": "test"}
    assert client.get(url + "?clause=unknown", headers=headers).status_code == 404
    assert client.get(url + "?clause=none", headers=headers).json()["explanation"] == ""
