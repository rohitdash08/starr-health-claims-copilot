import asyncio

import httpx
import pytest

from adjudication_service.main import create_app


@pytest.mark.parametrize(("path", "status"), [("live", "alive"), ("ready", "ready")])
def test_health(path: str, status: str) -> None:
    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.get(f"/health/{path}")

    response = asyncio.run(request())
    assert response.status_code == 200
    assert response.json() == {"service": "adjudication-service", "status": status}


def test_identity_and_unknown_path() -> None:
    app = create_app()
    assert app.title == "adjudication-service"

    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.get("/unknown")

    assert asyncio.run(request()).status_code == 404
