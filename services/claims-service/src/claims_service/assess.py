"""Durable, leased stage after receipt. No settlement capability."""

import os
import time
from typing import Any, Literal
from uuid import UUID

import httpx
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    patient_name: str | None
    admission_date: str | None
    discharge_date: str | None
    diagnosis: str | None
    total_billed: float | None = Field(ge=0)


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    decision: Literal["approve", "partial", "reject", "query"]
    payable_amount: float = Field(ge=0)
    fields: Fields
    fraud_flags: list[
        Literal[
            "duplicate_bill", "impossible_dates", "total_mismatch", "name_age_mismatch"
        ]
    ]


def service(name: str) -> str:
    return os.environ[name + "_INTERNAL_BASE"].rstrip("/")


def call(
    client: httpx.Client, name: str, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    response = client.post(
        service(name) + path,
        json=body,
        headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
    )
    response.raise_for_status()
    obj = response.json()
    if not isinstance(obj, dict):
        raise ValueError("Invalid service response")
    return obj


def assess(
    client: httpx.Client, job: UUID, request: dict[str, Any], last: bool
) -> dict[str, Any]:
    docs = call(client, "DOCUMENT", f"/internal/extract/{job}", {})
    try:
        policy = call(
            client,
            "INTEGRATION",
            "/internal/lookup",
            {"policy_number": request["policy_number"]},
        )
        if policy.get("PolicyNumber") != request["policy_number"]:
            raise ValueError("Unexpected policy")
    except (httpx.HTTPError, ValueError):
        if not last:
            raise
        policy = {}
    output = call(
        client,
        "ADJUDICATION",
        "/internal/assess",
        {"documents": docs, "policy": policy, "network": request["network"]},
    )
    result = Result.model_validate(output["result"])
    if not policy and result.decision != "query":
        raise ValueError("No policy for decision")
    output["result"] = result.model_dump()
    output["documents"] = docs
    return output


def step(client: httpx.Client) -> bool:
    # Fence stale workers with the attempt number, without locking during HTTP.
    with psycopg.connect() as db:
        row = db.execute("""UPDATE app.eval_intake SET attempts=attempts+1,
            lease_until=now()+interval '15 minutes'
            WHERE job=(SELECT job FROM app.eval_intake WHERE status='processing'
            AND received_at IS NOT NULL AND coalesce(lease_until,now())<=now()
            ORDER BY received_at LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING job,request,attempts""").fetchone()
    if not row:
        return False
    job, request, attempt = row
    details: dict[str, Any] = {"attempt": attempt}
    output = None
    try:
        output = assess(client, job, request, attempt >= 3)
        state = "ready"
        details["decision"] = output["result"]["decision"]
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        state = "failed" if attempt >= 3 else "processing"
        details["error"] = type(exc).__name__
    with psycopg.connect() as db:
        changed = db.execute(
            """UPDATE app.eval_intake SET status=%s, assessment=%s,
             ready_at=CASE WHEN %s THEN now() END,
             lease_until=now()+interval '4 seconds'
             WHERE job=%s AND attempts=%s AND status='processing'""",
            (state, Jsonb(output) if output else None, state == "ready", job, attempt),
        )
        if changed.rowcount:
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
              VALUES (%s,'assessment-worker',%s,%s)""",
                (job, state, Jsonb(details)),
            )
    return True


def run() -> None:
    with httpx.Client(timeout=httpx.Timeout(480, connect=5), trust_env=False) as client:
        while True:
            try:
                if not step(client):
                    time.sleep(1)
            except psycopg.Error as exc:
                print("Database unavailable", type(exc).__name__, flush=True)
                time.sleep(4)


if __name__ == "__main__":
    run()
