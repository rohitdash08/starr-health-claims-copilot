from unittest.mock import MagicMock

import psycopg
import pytest
from fastapi.testclient import TestClient

from claims_service.main import create_app


def test_officer_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICER_USERS", '{"officer1":"aaaaaaaaaaaaaaaaaaaaaaaa"}')
    monkeypatch.setenv("CLAIMIQ_SAMPLE_VIEWER", "true")
    db = MagicMock()
    connect = MagicMock()
    connect.return_value.__enter__.return_value = db
    monkeypatch.setattr(psycopg, "connect", connect)
    with TestClient(create_app(), base_url="https://testserver") as c:
        assert c.get("/desk/session").json() == {"user": None}
        c.headers["X-ClaimIQ"] = "desk"
        c.auth = ("sample-viewer", "")
        assert c.post("/desk/session").status_code == 403
        c.auth = ("officer1", "a" * 24)
        r = c.post("/desk/session")
        assert r.status_code == 200
        assert all(
            k in r.headers["set-cookie"]
            for k in ("HttpOnly", "SameSite=strict", "Secure", "Path=/desk")
        )
        c.auth = None
        db.execute.return_value.fetchone.return_value = ("officer1",)
        assert c.get("/desk/session").json() == {"user": "officer1"}
        del c.headers["X-ClaimIQ"]
        assert c.post("/desk/logout").status_code == 403
        c.headers["X-ClaimIQ"] = "desk"
        assert c.post("/desk/logout").status_code == 200
        assert "claimiq_officer" not in c.cookies
        assert c.get("/desk/queue").status_code == 401
