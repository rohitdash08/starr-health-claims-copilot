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
