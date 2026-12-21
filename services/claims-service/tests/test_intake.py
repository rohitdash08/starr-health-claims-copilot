import asyncio
from uuid import uuid4

import httpx
import pytest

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
