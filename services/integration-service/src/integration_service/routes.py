"""Internal adapter endpoints. Only a trusted manual approval service may submit."""

import hashlib
import os
import secrets
from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .soap import Core, CoreError

Identifier = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f]+$")
]


class Lookup(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    policy_number: Identifier


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    claim_id: Identifier
    officer: Identifier
    decision: Literal["approve", "partial", "reject"]
    payable_amount: Decimal = Field(ge=0, decimal_places=2, max_digits=16)
    remarks: str = Field(
        min_length=1, max_length=1000, pattern=r"^[^\x00-\x08\x0b-\x1f]+$"
    )
    approved: StrictBool
    source: Literal["manual"]


def authorize(value: str, variable: str) -> None:
    expected = os.getenv(variable, "")
    if not expected or not secrets.compare_digest(value.encode(), expected.encode()):
        raise HTTPException(404)


def submit(core: Core, decision: Decision) -> dict[str, str]:
    """Persist an immutable request before I/O. Recheck status on repeated calls."""
    amount = f"{decision.payable_amount:.2f}"
    fields = {
        "ClaimId": decision.claim_id,
        "Decision": decision.decision.upper(),
        "PayableAmount": amount,
        "Remarks": decision.remarks,
    }
    fingerprint = hashlib.sha256(
        decision.model_dump_json(exclude={"payable_amount"}).encode() + amount.encode()
    ).hexdigest()
    with psycopg.connect(autocommit=True, connect_timeout=5) as db:
        # Session lock released on close. Autocommit avoids a transaction across I/O.
        locked = db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (decision.claim_id,)
        ).fetchone()
        if not locked or not locked[0]:
            raise HTTPException(409, "Submission already in progress")
        db.execute(
            """INSERT INTO app.starr_submission
            (claim_id, request_id, payload_hash, officer)
            VALUES (%s,%s,%s,%s) ON CONFLICT (claim_id) DO NOTHING""",
            (decision.claim_id, uuid4(), fingerprint, decision.officer),
        )
        row = db.execute(
            """SELECT request_id,payload_hash,reference,attempts
            FROM app.starr_submission WHERE claim_id=%s""",
            (decision.claim_id,),
        ).fetchone()
        if not row or row[1] != fingerprint:
            raise HTTPException(409, "Decision differs from original submission")
        fields["RequestId"] = str(row[0])
        reference = row[2]
        if not reference:
            if row[3]:
                # Even matching amount cannot prove identity. Replay only the
                # durable RequestId after a successful status consultation.
                core.call("GetClaimStatus", {"ClaimId": decision.claim_id})

            def record_attempt() -> None:
                # Commit before each wire attempt, only after successful login.
                db.execute(
                    """UPDATE app.starr_submission SET attempts=attempts+1
                         WHERE claim_id=%s""",
                    (decision.claim_id,),
                )

            reply = core.call("SubmitClaimDecision", fields, before_send=record_attempt)
            reference = reply.get("ReferenceNumber")
            if not reference:
                raise CoreError("RECONCILIATION_REQUIRED")
            db.execute(
                """UPDATE app.starr_submission SET reference=%s
                       WHERE claim_id=%s""",
                (reference, decision.claim_id),
            )
        result = core.reconcile(fields, reference)
        db.execute(
            """UPDATE app.starr_submission SET remote_status=%s,
                   checked_at=now() WHERE claim_id=%s""",
            (result["Status"], decision.claim_id),
        )
        return result


def install(app: FastAPI) -> None:
    core = Core()

    @app.post("/internal/lookup", include_in_schema=False)
    def lookup(
        request: Lookup, x_intake_key: Annotated[str, Header()] = ""
    ) -> dict[str, str]:
        authorize(x_intake_key, "INTAKE_KEY")
        try:
            return core.lookup(request.policy_number)
        except CoreError as exc:
            code = str(exc)
            raise HTTPException(
                404 if code == "POLICY_NOT_FOUND" else 503, code
            ) from None

    @app.post("/internal/submit", include_in_schema=False)
    def officer_submit(
        request: Decision, x_officer_key: Annotated[str, Header()] = ""
    ) -> dict[str, str]:
        authorize(x_officer_key, "STARR_OFFICER_KEY")
        if (
            os.getenv("STARR_ENABLE_SUBMIT", "").lower() != "true"
            or x_officer_key == os.getenv("INTAKE_KEY")
            or not request.approved
        ):
            raise HTTPException(403, "Manual approval required")
        if request.decision == "reject" and request.payable_amount != 0:
            raise HTTPException(422, "Rejection must have zero payable")
        if request.decision != "reject" and request.payable_amount <= 0:
            raise HTTPException(422, "Payment must be positive")
        try:
            return submit(core, request)
        except CoreError as exc:
            raise HTTPException(503, str(exc)) from None
        except psycopg.Error:
            raise HTTPException(503, "Submission storage unavailable") from None
