import json

import httpx
import pytest
from fastapi.testclient import TestClient

from policy_service.main import create_app
from policy_service.wording import _validated, interpret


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
    _validated.cache_clear()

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
    _validated.cache_clear()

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


def test_retry_after_invalid_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    _validated.cache_clear()
    calls = 0

    def fake(*args: object, **kwargs: object) -> httpx.Response:
        nonlocal calls
        calls += 1
        timeout = kwargs["timeout"]
        assert isinstance(timeout, httpx.Timeout) and timeout.read == 90
        if calls == 1:
            raise httpx.ReadTimeout("cold start")
        quote = "wrong" if calls == 2 else "exact"
        return httpx.Response(
            200,
            request=httpx.Request("POST", "http://local"),
            json={"response": json.dumps({"quote": quote, "explanation": "safe"})},
        )

    monkeypatch.setattr(httpx, "post", fake)
    assert [interpret("mock", "http://local", "exact") for _ in range(4)] == [
        "",
        "safe",
        "safe",
        "safe",
    ]
    assert calls == 3


def test_bedrock_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from policy_service import wording

    monkeypatch.setenv("CLAIMIQ_BEDROCK", "true")
    monkeypatch.setenv("INTAKE_KEY", "test")
    _validated.cache_clear()
    client = Mock()
    monkeypatch.setattr(wording, "runtime", lambda: client)
    text = json.dumps(
        {"quote": wording.COPAY["SMART"], "explanation": "Age at admission matters."}
    )
    client.converse.side_effect = [
        {"stopReason": "max_tokens"},
        {
            "stopReason": "end_turn",
            "output": {"message": {"content": [{"text": text}]}},
        },
    ]
    api = TestClient(create_app())

    def get() -> dict[str, object]:
        return dict(
            api.get("/internal/wording/SMART", headers={"X-Intake-Key": "test"}).json()
        )

    assert not get()["explanation"]
    assert get()["model"] == "openai.gpt-oss-20b-1:0"
    assert get()["explanation"] == "Age at admission matters."
    assert client.converse.call_count == 2
    assert client.converse.call_args.kwargs["modelId"] == wording.BEDROCK_MODEL
    _validated.cache_clear()


def test_grouped_amount_and_citation() -> None:
    from policy_service.wording import ExplanationError, validate

    quote = "Surgery up to INR 40,000 per eye."
    text = "INR 40000, per eye."
    assert validate({"quote": quote, "explanation": text}, quote) == text
    for value in ("40001", "40000%", "41,000"):
        with pytest.raises(ExplanationError, match="unsupported_number"):
            validate({"quote": quote, "explanation": value}, quote)


@pytest.mark.parametrize(
    "raw,category",
    [("", "empty_response"), ("bad", "jsondecodeerror"), ("{}", "invalid_structure")],
)
def test_bad_output_is_not_cached(
    monkeypatch: pytest.MonkeyPatch, raw: str, category: str
) -> None:
    from unittest.mock import Mock

    _validated.cache_clear()
    fake = Mock(
        return_value=httpx.Response(
            200, json={"response": raw}, request=httpx.Request("POST", "http://local")
        )
    )
    monkeypatch.setattr(httpx, "post", fake)
    diag: dict[str, str] = {}
    assert interpret("mock", "http://local", "exact", diag) == ""
    assert fake.call_count == 2 and diag["error"] == category
    assert _validated.cache_info().currsize == 0
    assert fake.call_args.kwargs["json"]["format"]["properties"]["quote"]["enum"] == [
        "exact"
    ]


@pytest.mark.parametrize("plan", ["SMART", "FAMILY", "SENIOR"])
def test_replay_catalogue_is_explicit_and_preserves_legacy_quotes(
    monkeypatch: pytest.MonkeyPatch, plan: str
) -> None:
    from policy_service.wording import wording

    monkeypatch.setenv("INTAKE_KEY", "fixture")
    current = wording(plan, "fixture", "none")
    assert "prior_terms" not in current
    old = wording(plan, "fixture", "none", include_prior=True)["prior_terms"]
    assert old["version"] == current["version"] == "starr-v1.1"
    assert old["quotes"]["2.1"] == "subject to the limits in Section 4"
    assert {c for c, text in old["quotes"].items() if current["quotes"][c] != text} == {
        "2.1",
        "4.1",
        "4.2",
        "4.3",
    }
    for field in old.keys() - {"quotes"}:
        assert old[field] == current[field]
