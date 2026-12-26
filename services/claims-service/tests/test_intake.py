import asyncio
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from claims_service.main import create_app


@pytest.mark.parametrize(
    "mode,code",
    [
        ("off", 404),
        ("file", 422),
        ("host", 422),
        ("empty", 422),
        ("boolean", 422),
        ("private", 404),
    ],
)
def test_intake_boundary(monkeypatch: pytest.MonkeyPatch, mode: str, code: int) -> None:
    monkeypatch.delenv("EVAL_FILE_ORIGINS", raising=False)
    monkeypatch.setenv("ENABLE_EVAL_API", str(mode != "off"))
    monkeypatch.setenv("EVAL_PUBLIC_BASE", "https://claims.example")
    monkeypatch.setenv("EVAL_FILE_ORIGIN", "https://assets.example")
    monkeypatch.setenv("INTAKE_KEY", "x" * 40)

    async def request() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
        ) as client:
            if mode == "private":
                return await client.post(f"/internal/intake/{uuid4()}/start")
            files = {
                "file": ["file:///x"],
                "host": ["https://assets.example.evil/x"],
                "empty": [],
            }.get(mode, ["https://assets.example/x"])
            return await client.post(
                "/api/eval/claims",
                json={
                    "claim_id": "new",
                    "policy_number": "P",
                    "files": files,
                    "network": "true" if mode == "boolean" else True,
                },
            )

    assert asyncio.run(request()).status_code == code


def test_two_origins_preserve_intake_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_API", "true")
    monkeypatch.setenv("EVAL_PUBLIC_BASE", "https://claims.example")
    monkeypatch.setenv("EVAL_FILE_ORIGINS", "https://one.example,https://two.example")
    monkeypatch.setenv("INTAKE_KEY", "x" * 40)
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    monkeypatch.setattr("claims_service.intake.psycopg.connect", connect)
    endpoint = "/api/eval/claims"
    files = ["https://one.example/a", "https://TWO.example:443/b?sig=a%2Fb+q"]
    body = dict(claim_id="fixture", policy_number="test", files=files, network=True)
    with TestClient(create_app()) as client:
        invalid_requests: list[dict[str, object]] = [
            dict(network="true"),
            dict(files=files + ["https://other.example/b"]),
        ]
        for invalid in invalid_requests:
            assert client.post(endpoint, json=body | invalid).status_code == 422
        connect.assert_not_called()
        first = client.post(endpoint, json=body)
        assert first.status_code == 202
        job = UUID(first.json()["status_url"].rsplit("/", 1)[1])
        assert first.json() == {
            "status_url": f"https://claims.example{endpoint}/status/{job}"
        }
        assert db.execute.call_args_list[0].args[1][2].obj == body
        db.execute.return_value.fetchone.side_effect = [
            None,
            (job, body),
            ("queued", None),
        ]
        assert client.post(endpoint, json=body).json() == first.json()
        assert client.get(f"{endpoint}/status/{job}").json() == {"status": "queued"}
