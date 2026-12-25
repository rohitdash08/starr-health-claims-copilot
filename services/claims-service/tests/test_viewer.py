"""Public access is opt-in, sample-only and read-only."""

import json
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from claims_service.main import create_app


@pytest.mark.parametrize("enabled", [True, False])
def test_viewer(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"officer1": "a" * 24}))
    monkeypatch.setenv("CLAIMIQ_SAMPLE_VIEWER", str(enabled).lower())
    db = MagicMock()
    connect = MagicMock()
    connect.return_value.__enter__.return_value = db
    monkeypatch.setattr(psycopg, "connect", connect)
    with TestClient(create_app()) as c:
        assert c.get("/desk/capabilities").json() == {"samples": enabled}
        c.auth = ("sample-viewer", "")
        c.headers["X-ClaimIQ"] = "desk"
        path = f"/desk/{uuid4()}"
        assert c.get("/desk").status_code == 403
        assert (
            c.post(
                path + "/review",
                json=dict(decision="query", payable_amount=0, reason="x"),
            ).status_code
            == 403
        )
        assert c.post(path + "/submit").status_code == 403
        assert c.get(path + "/core").status_code == 403
        assert c.post("/desk/reassess", json={}).status_code == 403
        assert not connect.called
        if not enabled:
            assert c.get("/desk/queue").status_code == 403
            return
        db.execute.return_value.fetchone.return_value = None
        for suffix in ("", "/0/1"):
            assert c.get(path + suffix).status_code == 404
        assert c.post(path + "/assist", json={"question": "hi"}).status_code == 404
        db.execute.return_value.fetchone.return_value = {"rows": []}
        assert c.get("/desk/queue?source=manual").status_code == 200
        assert db.execute.call_args.args[1][:2] == ("sample", "sample")
