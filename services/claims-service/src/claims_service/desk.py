"""Authenticated synthetic pilot workspace. Manual decisions never edit eval results."""

import json
import os
import secrets
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StrictBool

from .assess import call, service
from .intake import Identifier


class Upload(BaseModel):
    claim_id: Identifier
    policy_number: Identifier
    network: StrictBool
    files: list[str] = Field(min_length=1, max_length=64)


class Action(BaseModel):
    decision: Literal["approve", "partial", "reject", "query"]
    payable_amount: float = Field(ge=0, allow_inf_nan=False)
    reason: str = Field(min_length=1, max_length=500)


def mount(app: FastAPI) -> None:
    if not os.getenv("OFFICER_USERS"):
        return
    users: dict[str, str] = json.loads(os.environ["OFFICER_USERS"])
    if not users or any(len(p) < 16 for p in users.values()):
        raise ValueError("Configure unique officer passwords of 16+ characters")

    def officer(
        request: Request,
        credentials: Annotated[HTTPBasicCredentials, Depends(HTTPBasic())],
    ) -> str:
        if request.method == "POST" and request.headers.get("X-ClaimIQ") != "desk":
            raise HTTPException(403)
        name = credentials.username
        if name not in users or not secrets.compare_digest(
            credentials.password.encode(), users[name].encode()
        ):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
        return name

    auth = [Depends(officer)]

    @app.get("/", dependencies=auth, include_in_schema=False)
    def desk() -> HTMLResponse:
        return HTMLResponse(
            Path(__file__).with_name("desk.html").read_text(encoding="utf8"),
            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
        )

    @app.get("/desk", dependencies=auth)
    def queue() -> list[dict[str, Any]]:
        with psycopg.connect(row_factory=dict_row) as db:
            return db.execute("""SELECT job,claim_id,status,source,
                created_at,reviewed_at,
                assessment->'result'->>'decision' AS decision,
                round(extract(epoch FROM
                coalesce(reviewed_at,now())-created_at)) AS seconds
                FROM app.eval_intake ORDER BY created_at DESC LIMIT 250""").fetchall()

    @app.post("/desk", status_code=202)
    def upload(data: Upload, actor: Annotated[str, Depends(officer)]) -> dict[str, str]:
        if sum(map(len, data.files)) > 112_000_000:
            raise HTTPException(413)
        job = uuid4()
        with psycopg.connect() as db:
            row = db.execute(
                """INSERT INTO app.eval_intake
                (job,claim_id,status,source,request)
                VALUES (%s,%s,'processing','manual',%s)
                ON CONFLICT DO NOTHING RETURNING job""",
                (job, data.claim_id, Jsonb(data.model_dump(exclude={"files"}))),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Claim ID already used")
            try:
                with httpx.Client(timeout=90, trust_env=False) as client:
                    call(
                        client,
                        "DOCUMENT",
                        f"/internal/upload/{job}",
                        {"files": data.files},
                    )
            except httpx.HTTPError as e:
                raise HTTPException(502, "Document upload failed") from e
            db.execute(
                "UPDATE app.eval_intake SET received_at=now() WHERE job=%s", (job,)
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,%s,'upload','{}')""",
                (job, actor),
            )
        return {"job": str(job)}

    @app.get("/desk/queue", dependencies=auth)
    def page_queue(
        q: Annotated[str, Query(max_length=128)] = "",
        stage: Annotated[int, Query(ge=0, le=4)] = 0,
        page: Annotated[int, Query(ge=1, le=1000000)] = 1,
        order: Literal["newest", "oldest", "elapsed"] = "newest",
        source: Literal["all", "manual", "eval"] = "all",
    ) -> dict[str, Any]:
        with psycopg.connect(row_factory=dict_row) as db:
            row = db.execute(
                """WITH selected AS (
              SELECT job,claim_id,status,source,created_at,reviewed_at,
              assessment->'result'->>'decision' AS decision,
              round(extract(epoch FROM
                 coalesce(reviewed_at,now())-created_at)) AS seconds,
              CASE WHEN reviewed_at IS NOT NULL THEN 3 WHEN status='ready' THEN 1
                   WHEN status='failed' THEN 4 ELSE 2 END AS bucket
              FROM app.eval_intake WHERE (%s='all' OR source=%s)
              AND strpos(lower(claim_id),lower(%s))>0
            ), page_rows AS (
              SELECT * FROM selected WHERE %s=0 OR bucket=%s ORDER BY
              CASE WHEN %s='elapsed' THEN seconds END DESC,
              CASE WHEN %s='oldest' THEN created_at END ASC,created_at DESC,job
              LIMIT 12 OFFSET %s
            )
            SELECT ARRAY[count(*),count(*) FILTER(WHERE bucket=1),
             count(*) FILTER(WHERE bucket=2),count(*) FILTER(WHERE bucket=3),
             count(*) FILTER(WHERE bucket=4)] AS counts,
             round(avg(seconds) FILTER(WHERE bucket=3)) AS average,
             coalesce((SELECT jsonb_agg(to_jsonb(p)-'bucket') FROM page_rows p),
              '[]'::jsonb) AS rows FROM selected""",
                (
                    source,
                    source,
                    q.strip(),
                    stage,
                    stage,
                    order,
                    order,
                    (page - 1) * 12,
                ),
            ).fetchone()
            assert row is not None
            return row

    @app.get("/desk/{job}/core", dependencies=auth)
    def core_status(job: UUID) -> dict[str, Any]:
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT claim_id FROM app.eval_intake
             WHERE job=%s AND source='manual' AND reviewed_at IS NOT NULL""",
                (job,),
            ).fetchone()
        if not row or not os.getenv("STARR_OFFICER_KEY"):
            raise HTTPException(404)
        try:
            reply = httpx.post(
                service("INTEGRATION") + "/internal/status",
                json={"claim_id": row[0]},
                headers={"X-Officer-Key": os.environ["STARR_OFFICER_KEY"]},
                timeout=6,
                trust_env=False,
            )
            reply.raise_for_status()
            return dict(reply.json())
        except (httpx.HTTPError, ValueError):
            raise HTTPException(503, "Core status unavailable") from None

    @app.get("/desk/{job}", dependencies=auth)
    def detail(job: UUID) -> dict[str, Any]:
        with psycopg.connect(row_factory=dict_row) as db:
            row = db.execute(
                """SELECT job,claim_id,status,source,assessment,reviewed_at
                FROM app.eval_intake WHERE job=%s""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(404)
            row["can_submit"] = os.getenv("STARR_ENABLE_SUBMIT") == "true"
            row["audit"] = db.execute(
                """SELECT actor,event,at,detail FROM app.claim_audit
                WHERE job=%s ORDER BY id""",
                (job,),
            ).fetchall()
            return row

    @app.get("/desk/{job}/{ordinal}/{page}", dependencies=auth)
    def page_image(job: UUID, ordinal: int, page: int) -> Response:
        response = httpx.get(
            service("DOCUMENT") + f"/internal/page/{job}/{ordinal}/{page}",
            headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
            timeout=30,
            trust_env=False,
        )
        if response.status_code != 200:
            raise HTTPException(404)
        return Response(
            response.content,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/desk/{job}/review")
    def review(
        job: UUID, action: Action, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, bool]:
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT assessment->'result' FROM app.eval_intake
                WHERE job=%s AND status='ready' AND reviewed_at IS NULL
                FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Already reviewed or not ready")
            prior = row[0]
            amount = action.payable_amount
            billed = prior["fields"]["total_billed"] or 0
            if (
                not action.reason.strip()
                or amount > billed
                or (action.decision == "reject" and amount != 0)
                or (action.decision == "approve" and (amount != billed or amount == 0))
                or (action.decision == "partial" and not 0 < amount < billed)
            ):
                raise HTTPException(422, "Check reason and amount against billed total")
            db.execute(
                "UPDATE app.eval_intake SET reviewed_at=now() WHERE job=%s", (job,)
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,%s,'review',%s)""",
                (job, actor, Jsonb({"before": prior, "after": action.model_dump()})),
            )
        return {"reviewed": True}

    @app.post("/desk/{job}/submit")
    def submit(job: UUID, actor: Annotated[str, Depends(officer)]) -> dict[str, Any]:
        if os.getenv("STARR_ENABLE_SUBMIT") != "true":
            raise HTTPException(403)
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT claim_id,actor,detail->'after' FROM app.eval_intake
                JOIN app.claim_audit USING(job) WHERE job=%s AND source='manual'
                AND reviewed_at IS NOT NULL AND event='review'""",
                (job,),
            ).fetchone()
            if not row or row[1] != actor or row[2]["decision"] == "query":
                raise HTTPException(403)
            action = row[2]
            existing = db.execute(
                "SELECT detail FROM app.claim_audit WHERE job=%s "
                "AND event='core' ORDER BY id LIMIT 1",
                (job,),
            ).fetchone()
            if existing:
                return dict(existing[0])
            db.commit()
            try:
                response = httpx.post(
                    service("INTEGRATION") + "/internal/submit",
                    json={
                        "claim_id": row[0],
                        "officer": actor,
                        "source": "manual",
                        "approved": True,
                        "decision": action["decision"],
                        "payable_amount": action["payable_amount"],
                        "remarks": action["reason"],
                    },
                    headers={"X-Officer-Key": os.environ["STARR_OFFICER_KEY"]},
                    timeout=90,
                    trust_env=False,
                )
            except httpx.HTTPError:
                raise HTTPException(502, "Check core status before retrying") from None
            if response.status_code != 200:
                raise HTTPException(
                    502, "Core response unresolved. Reconcile before retry."
                )
            result: dict[str, Any] = response.json()
            db.execute(
                "SELECT job FROM app.eval_intake WHERE job=%s FOR UPDATE", (job,)
            )
            if db.execute(
                "SELECT 1 FROM app.claim_audit WHERE job=%s AND event='core'", (job,)
            ).fetchone():
                return result
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,%s,'core',%s)""",
                (job, actor, Jsonb(result)),
            )
            return result
