"""Opt in with M6_TEST_DSN pointing to a disposable claimiq_m6_test database."""

import os
import time
import xml.etree.ElementTree as xml
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi import HTTPException

from integration_service.routes import Decision, submit
from integration_service.soap import ENV, NS, Core, CoreError


def test_recover_with_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    dsn = os.getenv("M6_TEST_DSN")
    if not dsn:
        pytest.skip("Set M6_TEST_DSN for the PostgreSQL recovery test")
    connect = psycopg.connect
    with connect(dsn, autocommit=True) as db:
        assert db.info.dbname == "claimiq_m6_test"
        db.execute("CREATE SCHEMA IF NOT EXISTS app")
        schema = Path(__file__).parents[1] / "src/integration_service/submission.sql"
        db.execute(schema.read_text(encoding="utf8"))
        monkeypatch.setattr(psycopg, "connect", lambda **kw: connect(dsn, **kw))
        monkeypatch.setenv("STARR_SOAP_USERNAME", "test")
        monkeypatch.setenv("STARR_SOAP_PASSWORD", "test")
        monkeypatch.setattr(time, "sleep", lambda _: None)
        decision = Decision.model_validate(
            dict(
                claim_id=str(uuid4()),
                officer="test",
                decision="partial",
                payable_amount="10.50",
                approved=True,
                source="manual",
                remarks="checked",
            )
        )
        actions: list[str] = []
        accepted: set[str] = set()

        def handle(req: httpx.Request) -> httpx.Response:
            op = req.headers["SOAPAction"]
            actions.append(op)
            content = "<SessionToken>T</SessionToken>"
            if op == "SubmitClaimDecision":
                key = xml.fromstring(req.content).findtext(".//" + NS + "RequestId")
                assert key
                if key not in accepted:
                    accepted.add(key)
                    raise httpx.ReadTimeout("lost reply after commit")
                content = "<ReferenceNumber>R</ReferenceNumber><Status>OK</Status>"
            elif op == "GetClaimStatus":
                content = (
                    "<ReferenceNumber>R</ReferenceNumber><Status>OK</Status>"
                    "<PayableAmount>10.50</PayableAmount>"
                )
            else:
                assert op == "Login"
            return httpx.Response(
                200,
                content=(
                    f'<s:Envelope xmlns:s="{ENV[1:-1]}"><s:Body><{op}Response>'
                    f"{content}</{op}Response></s:Body></s:Envelope>"
                ).encode(),
            )

        def adapter() -> Core:
            return Core(httpx.MockTransport(handle))

        key = (decision.claim_id,)
        with db.transaction():
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", key)
            with pytest.raises(HTTPException) as busy:
                submit(adapter(), decision)
            assert busy.value.status_code == 409 and not actions
        with pytest.raises(CoreError, match="UNAVAILABLE"):
            submit(adapter(), decision)
        assert submit(adapter(), decision) == {"ReferenceNumber": "R", "Status": "OK"}
        assert submit(adapter(), decision)["Status"] == "OK"
        assert len(accepted) == 1
        assert [a for a in actions if a != "Login"] == [
            "SubmitClaimDecision",
            "GetClaimStatus",
            "SubmitClaimDecision",
            "GetClaimStatus",
            "GetClaimStatus",
        ]
        row = db.execute(
            """SELECT request_id::text, attempts, reference, remote_status,
        checked_at IS NOT NULL FROM app.starr_submission WHERE claim_id=%s""",
            key,
        ).fetchone()
        assert row == (next(iter(accepted)), 2, "R", "OK", True)
        db.execute("DELETE FROM app.starr_submission WHERE claim_id=%s", key)
