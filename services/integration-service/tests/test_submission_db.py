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


def test_cron_read_only_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from integration_service.scheduler import run_due, snapshot

    dsn = os.getenv("M6_TEST_DSN")
    if not dsn:
        pytest.skip("Set M6_TEST_DSN")
    connect = psycopg.connect
    with connect(dsn, autocommit=True) as db:
        assert db.info.dbname == "claimiq_m6_test"
        db.execute("CREATE SCHEMA IF NOT EXISTS app")
        sql = (
            Path(__file__).parents[1] / "src/integration_service/submission.sql"
        ).read_text()
        db.execute(sql)
        db.execute(sql)
        monkeypatch.setattr(psycopg, "connect", lambda **kw: connect(dsn, **kw))
        cid = str(uuid4())
        core = Mock(spec=Core)
        core.reconcile.side_effect = [
            CoreError("UNAVAILABLE"),
            {"ReferenceNumber": "R", "Status": "OK"},
        ]
        db.execute(
            """INSERT INTO app.starr_submission
        (claim_id,request_id,payload_hash,officer,attempts,expected_amount,expected_decision,due_at)
        VALUES(%s,%s,'hash','demo',1,10.5,'PARTIAL',now())""",
            (cid, uuid4()),
        )
        monkeypatch.setenv("STARR_ENABLE_SUBMIT", "true")
        assert run_due(core) == 0 and snapshot(cid)["state"] == "unconfirmed"
        db.execute(
            "UPDATE app.starr_submission SET reference='R' WHERE claim_id=%s", (cid,)
        )
        monkeypatch.setenv("STARR_ENABLE_SUBMIT", "false")
        assert run_due(core) == 0
        monkeypatch.setenv("STARR_ENABLE_SUBMIT", "true")
        with db.transaction():
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (cid,))
            assert run_due(core) == 0
        assert run_due(core) == 1 and run_due(core) == 0
        assert snapshot(cid)["state"] == "pending"
        db.execute(
            "UPDATE app.starr_submission SET due_at=now() WHERE claim_id=%s", (cid,)
        )
        assert run_due(core) == 1 and run_due(core) == 0
        state = snapshot(cid)
        assert state["state"] == "matched" and state["checks"] == 2
        assert [h["outcome"] for h in state["history"]] == ["matched", "unresolved"]
        core.reconcile.assert_called_with(
            {"ClaimId": cid, "PayableAmount": "10.50", "Decision": "PARTIAL"}, "R"
        )
        assert not core.call.called
        db.execute(
            "UPDATE app.starr_submission SET remote_status=NULL,checks=5,"
            "due_at=now() WHERE claim_id=%s",
            (cid,),
        )
        core.reconcile.side_effect = CoreError("RECONCILIATION_REQUIRED")
        assert run_due(core) == 1 and run_due(core) == 0
        assert snapshot(cid)["state"] == "attention"
        db.execute("DELETE FROM app.starr_submission WHERE claim_id=%s", (cid,))


def test_cron_tick() -> None:
    from datetime import UTC, datetime

    from integration_service.scheduler import next_tick

    now = datetime(2026, 1, 1, 1, 59, 59, tzinfo=UTC)
    assert next_tick("*/5 * * * *", now) == datetime(2026, 1, 1, 2, tzinfo=UTC)
    with pytest.raises(ValueError):
        next_tick("* *", now)
