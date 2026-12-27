import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from claims_service.assess import Result, assess
from claims_service.main import create_app


def sample() -> dict[str, object]:
    return dict(
        claim_type="inpatient",
        decision="query",
        payable_amount=100,
        fields=dict(
            patient_name="A",
            admission_date="2026-01-01",
            discharge_date="2026-01-02",
            diagnosis="B",
            total_billed=100,
        ),
        fraud_flags=["duplicate_bill"],
    )


@pytest.mark.parametrize(
    "field,bad",
    [
        ("claim_type", "unknown"),
        ("decision", "pay"),
        ("payable_amount", -1),
        ("payable_amount", float("nan")),
        ("fraud_flags", ["mismatch"]),
        ("fields", {}),
        ("private", True),
    ],
)
def test_reject_contract_drift(field: str, bad: object) -> None:
    with pytest.raises(ValidationError):
        Result.model_validate({**sample(), field: bad})


@pytest.mark.parametrize("down", [True, False])
def test_no_settlement(monkeypatch: pytest.MonkeyPatch, down: bool) -> None:
    monkeypatch.setenv("INTAKE_KEY", "x" * 40)
    for name in ("INTEGRATION", "DOCUMENT", "ADJUDICATION"):
        monkeypatch.setenv(name + "_INTERNAL_BASE", "http://test")
    job = uuid4()

    def dispatch(req: httpx.Request) -> httpx.Response:
        assert req.headers["X-Intake-Key"] == "x" * 40
        if req.url.path == f"/internal/extract/{job}":
            return httpx.Response(200, json={"pages": []})
        if req.url.path == "/internal/lookup":
            return httpx.Response(503 if down else 200, json={"PolicyNumber": "P"})
        assert req.url.path == "/internal/assess"
        assert json.loads(req.content)["network"] is False
        assert bool(json.loads(req.content)["policy"]) != down
        return httpx.Response(200, json={"result": sample()})

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as client:
        data = {"policy_number": "P", "network": False}
        if down:
            with pytest.raises(httpx.HTTPStatusError):
                assess(client, job, data, False)
        assert assess(client, job, data, True)["result"] == sample()


def test_desk_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"demo": "z" * 30}))
    monkeypatch.setenv("ENABLE_EVAL_API", "false")
    monkeypatch.setenv("STARR_ENABLE_SUBMIT", "false")

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
        ) as client:
            assert (await client.get("/desk")).status_code == 401
            assert (await client.get("/desk/queue")).status_code == 401
            assert (await client.get(f"/desk/{uuid4()}/core")).status_code == 401
            client.auth = ("demo", "z" * 30)
            assert (await client.get("/")).status_code == 200
            for bad in (
                "page=0",
                "stage=5",
                "source=unknown",
                "order=random",
                "q=" + "z" * 129,
            ):
                assert (await client.get("/desk/queue?" + bad)).status_code == 422
            assert (await client.post("/api/eval/claims")).status_code == 404
            path = f"/desk/{uuid4()}/submit"
            assert (await client.post(path)).status_code == 403
            assert (
                await client.post(path, headers={"X-ClaimIQ": "desk"})
            ).status_code == 403

    asyncio.run(check())
