"""Loopback operator import of synthetic claims. Never routed by public Nginx."""

import hashlib
import os
import secrets
from typing import Annotated, Any
from uuid import NAMESPACE_URL, uuid5

import httpx
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .assess import call
from .intake import Identifier


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    claim_id: str = Field(pattern=r"^CLM[0-9]{3}$")
    policy_number: Identifier
    network: StrictBool
    files: list[str] = Field(min_length=1, max_length=64)
    retry_failed: StrictBool = False

    def metadata(self) -> dict[str, Any]:
        return {
            "policy_number": self.policy_number,
            "network": self.network,
            "attachment_hashes": [
                hashlib.sha256(content.encode()).hexdigest() for content in self.files
            ],
        }


def authorize(x_intake_key: Annotated[str, Header()] = "") -> None:
    expected = os.environ.get("INTAKE_KEY", "")
    if len(expected) < 32 or not secrets.compare_digest(
        x_intake_key.encode(), expected.encode()
    ):
        raise HTTPException(404)


def save_sample(data: Sample) -> str:
    if sum(map(len, data.files)) > 112_000_000:
        raise HTTPException(413)
    identifier = "sample-" + data.claim_id
    # Stable job makes a retry safe after a successful document write but
    # failed claims commit. Document service verifies the existing bytes.
    job = uuid5(NAMESPACE_URL, "urn:claimiq:sample:v1:" + identifier)
    meta = data.metadata()
    with psycopg.connect() as db:
        created = db.execute(
            """INSERT INTO app.eval_intake(job,claim_id,status,source,request)
            VALUES (%s,%s,'processing','sample',%s)
            ON CONFLICT DO NOTHING RETURNING job""",
            (job, identifier, Jsonb(meta)),
        ).fetchone()
        if not created:
            prior = db.execute(
                """SELECT request,status,reviewed_at,
                   assessment->'reasons' ? 'policy_unavailable'
                   FROM app.eval_intake WHERE job=%s
                   AND source='sample' AND claim_id=%s FOR UPDATE""",
                (job, identifier),
            ).fetchone()
            if not prior or prior[0] != meta:
                raise HTTPException(409, "Sample identity or content changed")
            recoverable = prior[1] == "failed" or (prior[1] == "ready" and prior[3])
            if not recoverable or prior[2] or not data.retry_failed:
                return str(prior[1])
            db.execute(
                """UPDATE app.eval_intake SET attempts=0,lease_until=NULL,
                assessment=NULL,ready_at=NULL,
                status='processing' WHERE job=%s""",
                (job,),
            )
        else:
            try:
                with httpx.Client(timeout=90, trust_env=False) as client:
                    result = call(
                        client,
                        "DOCUMENT",
                        f"/internal/upload/{job}",
                        {"files": data.files, "sample": True},
                    )
                    if result["received"] != len(data.files):
                        raise ValueError("Incomplete document upload")
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                raise HTTPException(502, "Sample upload failed") from exc
            db.execute(
                "UPDATE app.eval_intake SET received_at=now() WHERE job=%s", (job,)
            )
        db.execute(
            """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,'sample-import',%s,%s)""",
            (
                job,
                "upload" if created else "retry",
                Jsonb({"files": len(data.files), "network": data.network}),
            ),
        )
        return "processing"


def install_samples(app: FastAPI) -> None:
    @app.post(
        "/internal/samples", dependencies=[Depends(authorize)], include_in_schema=False
    )
    def upload(data: Sample) -> dict[str, str]:
        return {"status": save_sample(data)}

    @app.get(
        "/internal/samples", dependencies=[Depends(authorize)], include_in_schema=False
    )
    def progress() -> dict[str, Any]:
        with psycopg.connect() as db:
            rows = db.execute("""SELECT claim_id,status,
                jsonb_array_length(assessment->'documents'->'pages'),
                assessment->'reasons' ? 'policy_unavailable',
                assessment->'result'->>'decision'
                FROM app.eval_intake WHERE source='sample'""").fetchall()
            return {
                cid: dict(
                    status=status,
                    pages=pages,
                    policy_unavailable=missing,
                    decision=decision,
                )
                for cid, status, pages, missing, decision in rows
            }
