"""Cookie-authenticated manual intake. No external services or settlement."""

import json
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from claims_service.main import create_app


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, MagicMock, MagicMock]:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"fixture": "a" * 24}))
    monkeypatch.setenv("CLAIMIQ_SAMPLE_VIEWER", "true")
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    monkeypatch.setattr(psycopg, "connect", connect)
    handoff = MagicMock()
    monkeypatch.setattr("claims_service.desk.call", handoff)
    client = TestClient(create_app())
    client.headers["X-ClaimIQ"] = "desk"
    assert (
        client.post("/desk/session", auth=("fixture", "a" * 24), json={}).status_code
        == 200
    )
    return client, db, handoff


def payload(count: int = 1) -> dict[str, object]:
    return {
        "claim_id": str(uuid4()),
        "policy_number": str(uuid4()),
        "network": False,
        "files": ["AA==", "AQ=="][:count],
    }


@pytest.mark.parametrize("count", [1, 2])
def test_intake_cookie_to_queue(
    desk: tuple[TestClient, MagicMock, MagicMock], count: int
) -> None:
    client, db, handoff = desk
    body = payload(count)
    db.execute.return_value.fetchone.side_effect = [("fixture",), (1,)]
    handoff.return_value = {"received": count}
    reply = client.post("/desk", json=body)
    assert reply.status_code == 202
    job = reply.json()["job"]
    assert handoff.call_args.args[1:] == (
        "DOCUMENT",
        f"/internal/upload/{job}",
        {"files": body["files"]},
    )
    statements = [c.args[0] for c in db.execute.call_args_list]
    assert "received_at=now()" in statements[-2] and "claim_audit" in statements[-1]
    db.execute.return_value.fetchone.side_effect = [
        ("fixture",),
        {"rows": [{"job": job}]},
    ]
    assert client.get("/desk/queue?source=manual").json()["rows"][0]["job"] == job


def test_denied_and_conflicting_submissions(
    desk: tuple[TestClient, MagicMock, MagicMock],
) -> None:
    client, db, handoff = desk
    body = payload()
    db.execute.return_value.fetchone.side_effect = [
        None,
        ("fixture",),
        None,
        ("fixture",),
    ]
    assert client.post("/desk", json=body).status_code == 401
    assert (
        client.post("/desk", json=body, auth=("sample-viewer", "")).status_code == 403
    )
    assert client.post("/desk", json=body).status_code == 409
    assert client.post("/desk", json={**body, "policy_number": " "}).status_code == 422
    client.headers.pop("X-ClaimIQ")
    assert client.post("/desk", json=body).status_code == 403
    handoff.assert_not_called()


@pytest.mark.parametrize("status", [422, 503, 200])
def test_invalid_handoff(
    desk: tuple[TestClient, MagicMock, MagicMock], status: int
) -> None:
    client, db, handoff = desk
    db.execute.return_value.fetchone.side_effect = [("fixture",), (1,)]
    if status != 200:
        req = httpx.Request("POST", "http://internal")
        handoff.side_effect = httpx.HTTPStatusError(
            "private", request=req, response=httpx.Response(status)
        )
    else:
        handoff.return_value = {"received": 0}
    result = client.post("/desk", json=payload())
    assert result.status_code == (422 if status == 422 else 502)
    assert "private" not in result.text
    assert not any("received_at=now()" in c.args[0] for c in db.execute.call_args_list)


def test_retry_failed_manual_only(
    desk: tuple[TestClient, MagicMock, MagicMock],
) -> None:
    client, db, handoff = desk
    job = uuid4()
    db.execute.return_value.fetchone.side_effect = [
        ("fixture",),
        (job,),
        ("fixture",),
        None,
    ]
    path = f"/desk/{job}/retry"
    assert client.post(path, json={}, auth=("sample-viewer", "")).status_code == 403
    assert client.post(path, json={}).is_success
    assert client.post(path, json={}).status_code == 409
    sql = [call.args[0] for call in db.execute.call_args_list]
    assert sum("'retry'" in query for query in sql) == 1
    assert "source='manual'" in sql[-1] and "status='failed'" in sql[-1]
    handoff.assert_not_called()
