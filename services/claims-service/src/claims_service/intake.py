"""Evaluation intake. Only the worker can fetch source URLs or report progress."""

import os
import secrets
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints

from .file_origins import document_url, trusted_origins


def ready_result(result: dict[str, Any]) -> dict[str, Any]:
    # Earlier results lack discharge text. Project same-day evidence on read.
    fields = result.get("fields", {})
    start = fields.get("admission_date")
    kind = "daycare" if start and start == fields.get("discharge_date") else "inpatient"
    return {"claim_type": kind, **result}


Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f]+$"
    ),
]


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: Identifier
    policy_number: Identifier
    files: list[Annotated[str, Field(min_length=1, max_length=8192)]] = Field(
        min_length=1, max_length=64
    )
    network: StrictBool


def install(app: FastAPI) -> None:
    if os.getenv("ENABLE_EVAL_API", "false").lower() != "true":
        return
    base = os.environ["EVAL_PUBLIC_BASE"].rstrip("/")
    origins = trusted_origins()
    key = os.environ["INTAKE_KEY"]
    if len(key) < 32:
        raise ValueError("Invalid intake configuration")

    def worker(x_intake_key: Annotated[str, Header()] = "") -> None:
        if not secrets.compare_digest(x_intake_key.encode(), key.encode()):
            raise HTTPException(404)

    @app.exception_handler(psycopg.Error)
    async def unavailable(request: Request, exc: psycopg.Error) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Storage unavailable"})

    @app.post("/api/eval/claims", status_code=202)
    def register(claim: Claim) -> dict[str, str]:
        try:
            for url in claim.files:
                document_url(url, origins)
        except ValueError:
            raise HTTPException(422, "Invalid file origin") from None
        body = claim.model_dump(mode="json")
        job = uuid4()
        with psycopg.connect() as db:
            created = db.execute(
                """INSERT INTO app.eval_intake(job,claim_id,request)
                VALUES (%s,%s,%s) ON CONFLICT(claim_id) DO NOTHING RETURNING job""",
                (job, claim.claim_id, Jsonb(body)),
            ).fetchone()
            if created:
                db.execute("INSERT INTO app.eval_outbox(job) VALUES (%s)", (job,))
            else:
                row = db.execute(
                    "SELECT job, request FROM app.eval_intake WHERE claim_id=%s",
                    (claim.claim_id,),
                ).fetchone()
                if not row or row[1] != body:
                    raise HTTPException(409, "Conflicting claim ID")
                job = row[0]
        return {"status_url": f"{base}/api/eval/claims/status/{job}"}

    @app.get("/api/eval/claims/status/{job}")
    def status(job: UUID) -> dict[str, Any]:
        with psycopg.connect() as db:
            row = db.execute(
                "SELECT status,assessment->'result' FROM app.eval_intake "
                "WHERE job=%s AND source='eval'",
                (job,),
            ).fetchone()
        if not row:
            raise HTTPException(404)
        if row[0] == "ready":
            return {"status": "ready", "result": ready_result(row[1])}
        return {"status": row[0]}

    @app.post(
        "/internal/intake/{job}/{action}",
        dependencies=[Depends(worker)],
        include_in_schema=False,
    )
    def update(
        job: UUID, action: Literal["start", "received", "failed"]
    ) -> dict[str, Any]:
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT status,received_at,request FROM app.eval_intake
                WHERE job=%s FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(404)
            if row[1] or row[0] == "failed":
                return {"done": True}
            db.execute(
                """UPDATE app.eval_intake SET status=%s,
                received_at=CASE WHEN %s THEN now() ELSE NULL END WHERE job=%s""",
                (
                    "failed" if action == "failed" else "processing",
                    action == "received",
                    job,
                ),
            )
            return {"files": row[2]["files"]} if action == "start" else {"done": True}
