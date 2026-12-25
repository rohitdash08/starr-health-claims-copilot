import base64
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image

from document_service.evidence import name_crop


def test_crop_bounds() -> None:
    image = Image.new("RGB", (1000, 1000))
    crop = name_crop(image, [0.1, 0.2, 0.5, 0.24])
    assert Image.open(BytesIO(base64.b64decode(crop))).size == (407, 47)
    with pytest.raises(HTTPException):
        name_crop(image, [0, 0, 1, 1])


def test_vision_only_uses_named_line(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, MagicMock
    from uuid import uuid4

    import httpx
    import psycopg
    from fastapi.testclient import TestClient

    from document_service.main import create_app

    monkeypatch.setenv("INTAKE_KEY", "test")
    monkeypatch.setenv("CLAIMIQ_NAME_MODEL", "test")
    db = MagicMock()
    conn = db.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = (
        {
            "fields": [{"field": "patient_name", "line": 0}],
            "lines": [{"box": [0.1, 0.2, 0.5, 0.24]}],
        },
    )
    monkeypatch.setattr(psycopg, "connect", db)
    monkeypatch.setattr(
        "document_service.evidence._page", lambda *args: Image.new("RGB", (1000, 1000))
    )
    post = AsyncMock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("POST", "http://ollama"),
            json={"response": "Test Person"},
        )
    )
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    path = f"/internal/name-read/{uuid4()}/0/1/"
    with TestClient(create_app()) as c:
        assert c.post(path + "0").status_code == 404
        c.headers["X-Intake-Key"] = "test"
        assert c.post(path + "1").status_code == 404
        assert c.post(path + "0").json() == {"transcription": "Test Person"}
        assert post.await_count == 1


def test_vision_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from uuid import uuid4

    from document_service.evidence import name_read

    monkeypatch.delenv("CLAIMIQ_NAME_MODEL", raising=False)
    with pytest.raises(HTTPException) as error:
        asyncio.run(name_read(uuid4(), 0, 1, 0))
    assert error.value.status_code == 503
