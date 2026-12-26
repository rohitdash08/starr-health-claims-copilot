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
        assert c.post(path + "/member", json={}).status_code == 403
        assert c.post(path + "/submit").status_code == 403
        assert c.get(path + "/core").status_code == 403
        assert c.post("/desk/reassess", json={}).status_code == 403
        assert c.get("/desk/operations").status_code == 403
        assert c.get(path + "/original?revision=0&index=0").status_code == 403
        assert c.post(path + "/assignment", json={}).status_code == 403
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


def test_profile_has_no_operator_privileges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"officer1": "a" * 24}))
    monkeypatch.setenv(
        "CLAIMIQ_OFFICER_PROFILES",
        json.dumps({"officer1": ["Officer A", "Supervisor"]}),
    )
    monkeypatch.delenv("CLAIMIQ_REASSESS_OPERATORS", raising=False)
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    db.execute.return_value.fetchone.return_value = {"rows": []}
    monkeypatch.setattr(psycopg, "connect", connect)
    with TestClient(create_app()) as client:
        client.auth = ("officer1", "a" * 24)
        row = client.get("/desk/queue?decision=query&flagged=true").json()
        assert row["profile"] == ["Officer A", "Supervisor"]
        assert row["operator"] is False
        assert db.execute.call_args.args[1][7:10] == ("query", "query", True)
        assert client.get("/desk/queue?decision=invalid").status_code == 422


def test_sample_details_hide_officer_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"officer1": "a" * 24}))
    monkeypatch.setenv("CLAIMIQ_SAMPLE_VIEWER", "true")
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    db.execute.return_value.fetchone.side_effect = [
        (1,),
        {
            "source": "sample",
            "policy_number": "internal-only",
            "assessment": {
                "result": {"decision": "query"},
                "confirmed": [{"value": "internal-only"}],
                "provenance": {"actor": "internal-only"},
            },
        },
    ]
    monkeypatch.setattr(psycopg, "connect", connect)
    with TestClient(create_app()) as client:
        client.auth = ("sample-viewer", "")
        response = client.get(f"/desk/{uuid4()}")
        assert response.status_code == 200
        assert "internal-only" not in response.text
        assert response.json()["audit"] == []
        assert not response.json()["can_submit"]


def test_member_is_scoped_to_claim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFICER_USERS", json.dumps({"officer1": "a" * 24}))
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    db.execute.return_value.fetchone.return_value = ("own",)
    monkeypatch.setattr(psycopg, "connect", connect)
    lookup = MagicMock(
        return_value={
            "PolicyNumber": "own",
            "MemberName": "Fixture",
            "Age": "32",
            "Gender": "private",
        }
    )
    monkeypatch.setattr("claims_service.desk.call", lookup)
    with TestClient(create_app()) as client:
        client.auth = ("officer1", "a" * 24)
        client.headers["X-ClaimIQ"] = "desk"
        path = f"/desk/{uuid4()}/member"
        response = client.post(path, json={"policy_number": "other"})
        assert response.json() == {"name": "Fixture", "age": "32"}
        assert response.headers["cache-control"] == "no-store"
        assert lookup.call_args.args[1:] == (
            "INTEGRATION",
            "/internal/lookup",
            {"policy_number": "own"},
        )
        lookup.return_value["PolicyNumber"] = "other"
        assert client.post(path, json={}).status_code == 503
