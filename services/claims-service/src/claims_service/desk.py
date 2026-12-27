"""Authenticated synthetic pilot workspace. Manual decisions never edit eval results."""

import hashlib
import json
import os
import secrets
from decimal import Decimal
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
from .assistant import mount_assistant
from .coverage import eligible_in_full
from .intake import Identifier
from .operations import authorize, mount_operations, senior
from .revisions import Refresh, enqueue
from .samples import install_samples


class Upload(BaseModel):
    claim_id: Identifier
    policy_number: Identifier
    network: StrictBool | None
    files: list[str] = Field(min_length=1, max_length=64)


class Action(BaseModel):
    ownership: int = Field(ge=0)
    revision: int = Field(default=0, ge=0)
    decision: Literal["approve", "partial", "reject", "query"]
    payable_amount: float = Field(ge=0, allow_inf_nan=False)
    name_verified: StrictBool = False
    reason: str = Field(min_length=1, max_length=500)


def spelling_only(a: dict[str, Any]) -> bool:
    return (
        a.get("reasons") == ["verify_spelling"]
        and a["result"]["decision"] == "query"
        and not a["result"]["fraud_flags"]
        and eligible_in_full(
            {**a, "reasons": [], "result": {**a["result"], "decision": "partial"}}
        )
    )


def mount(app: FastAPI) -> None:
    install_samples(app)
    if not os.getenv("OFFICER_USERS"):
        return
    users: dict[str, str] = json.loads(os.environ["OFFICER_USERS"])
    if not users or any(len(p) < 16 for p in users.values()):
        raise ValueError("Configure unique officer passwords of 16+ characters")

    # Presentation only. Never use titles to infer permissions.
    profiles = {
        "officer1": ["Aarav Sharma", "Senior Claims Officer"],
        "officer2": ["Priya Mehta", "Senior Claims Officer"],
        "officer3": ["Rahul Verma", "Claims Officer"],
        "officer4": ["Neha Singh", "Claims Officer"],
        "officer5": ["Arjun Patel", "Claims Officer"],
    }
    overrides = json.loads(os.getenv("CLAIMIQ_OFFICER_PROFILES") or "{}")
    if not isinstance(overrides, dict) or any(
        not isinstance(v, list)
        or len(v) != 2
        or not all(isinstance(part, str) and 0 < len(part.strip()) <= 80 for part in v)
        for v in overrides.values()
    ):
        raise ValueError("Officer profiles must map IDs to [name, title]")
    profiles.update(overrides)
    public_samples = os.getenv("CLAIMIQ_SAMPLE_VIEWER") == "true"
    viewer = "sample-viewer"

    @app.get("/desk/capabilities", include_in_schema=False)
    def capabilities() -> dict[str, bool]:
        return {"samples": public_samples}

    cookie = "claimiq_officer"

    def digest(request: Request) -> str:
        return hashlib.sha256(request.cookies.get(cookie, "").encode()).hexdigest()

    def current(request: Request) -> str:
        if not request.cookies.get(cookie):
            raise HTTPException(401)
        with psycopg.connect(connect_timeout=4) as db:
            row = db.execute(
                """SELECT officer FROM app.officer_session
                WHERE token_hash=%s AND expires_at>now()""",
                (digest(request),),
            ).fetchone()
        if not row or row[0] not in users or row[0] == viewer:
            raise HTTPException(401)
        return str(row[0])

    def officer(
        request: Request,
        credentials: Annotated[
            HTTPBasicCredentials | None, Depends(HTTPBasic(auto_error=False))
        ],
    ) -> str:
        if credentials is None and not request.cookies.get(cookie):
            raise HTTPException(401)
        if request.method == "POST" and request.headers.get("X-ClaimIQ") != "desk":
            raise HTTPException(403)
        if credentials is None:
            route = request.scope["route"].path
            if request.headers.get("authorization") or not (
                route.startswith("/desk/")
                or (route == "/desk" and request.method == "POST")
            ):
                raise HTTPException(401)
            return current(request)
        name = credentials.username
        if name == viewer:
            if not public_samples:
                raise HTTPException(403)
            # Public sample access is a capability, never an officer credential.
            route = request.scope["route"].path
            if route == "/desk/queue":
                return viewer
            if route not in {
                "/desk/{job}",
                "/desk/{job}/{ordinal}/{page}",
                "/desk/{job}/assist",
            }:
                raise HTTPException(403)
            try:
                job = UUID(str(request.path_params["job"]))
            except ValueError:
                raise HTTPException(404) from None
            with psycopg.connect() as db:
                if not db.execute(
                    "SELECT 1 FROM app.eval_intake WHERE job=%s AND source='sample'",
                    (job,),
                ).fetchone():
                    raise HTTPException(404)
            return viewer
        if name not in users or not secrets.compare_digest(
            credentials.password.encode(), users[name].encode()
        ):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
        return name

    @app.post("/desk/session", include_in_schema=False)
    def sign_in(
        request: Request, response: Response, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, str]:
        if actor == viewer or not request.headers.get("authorization"):
            raise HTTPException(403)
        token = secrets.token_urlsafe(32)
        with psycopg.connect(connect_timeout=4) as db:
            db.execute(
                "DELETE FROM app.officer_session WHERE expires_at<=now() "
                "OR token_hash=%s",
                (digest(request),),
            )
            db.execute(
                """INSERT INTO app.officer_session(token_hash,officer,expires_at)
                VALUES(%s,%s,now()+interval '8 hours')""",
                (hashlib.sha256(token.encode()).hexdigest(), actor),
            )
        secure = (
            os.getenv("EVAL_PUBLIC_BASE", "").startswith("https://")
            or request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto") == "https"
        )
        response.set_cookie(
            cookie,
            token,
            httponly=True,
            secure=secure,
            samesite="strict",
            path="/desk",
            max_age=28800,
        )
        response.headers["Cache-Control"] = "no-store"
        return {"user": actor}

    @app.get("/desk/session", include_in_schema=False)
    def session_info(request: Request, response: Response) -> dict[str, str | None]:
        response.headers["Cache-Control"] = "no-store"
        return {"user": current(request) if request.cookies.get(cookie) else None}

    @app.post("/desk/logout", include_in_schema=False)
    def sign_out(request: Request, response: Response) -> dict[str, bool]:
        if request.headers.get("X-ClaimIQ") != "desk":
            raise HTTPException(403)
        with psycopg.connect(connect_timeout=4) as db:
            db.execute(
                "DELETE FROM app.officer_session WHERE token_hash=%s",
                (digest(request),),
            )
        response.delete_cookie(cookie, path="/desk", httponly=True, samesite="strict")
        return {"signed_out": True}

    auth = [Depends(officer)]
    mount_assistant(app, officer)
    mount_operations(app, officer, users, profiles)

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
                    receipt = call(
                        client,
                        "DOCUMENT",
                        f"/internal/upload/{job}",
                        {"files": data.files},
                    )
                    if receipt.get("received") != len(data.files):
                        raise ValueError("Incomplete receipt")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in {413, 422}:
                    raise HTTPException(
                        exc.response.status_code, "Invalid documents"
                    ) from None
                raise HTTPException(502, "Document service unavailable") from None
            except (httpx.HTTPError, ValueError):
                raise HTTPException(502, "Document receipt unconfirmed") from None
            db.execute(
                "UPDATE app.eval_intake SET received_at=now() WHERE job=%s", (job,)
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,%s,'upload','{}')""",
                (job, actor),
            )
        return {"job": str(job)}

    @app.post("/desk/{job}/retry", status_code=202, include_in_schema=False)
    def retry_manual(
        job: UUID, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, str]:
        # Preserve the attempt counter so a late worker cannot commit a stale result.
        with psycopg.connect() as db:
            updated = db.execute(
                """UPDATE app.eval_intake SET status='processing',lease_until=NULL
                   WHERE job=%s AND source='manual' AND status='failed'
                   AND received_at IS NOT NULL AND reviewed_at IS NULL
                   AND assessment IS NULL RETURNING job""",
                (job,),
            ).fetchone()
            if not updated:
                raise HTTPException(409, "Claim not eligible for retry")
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                       VALUES (%s,%s,'retry','{}')""",
                (job, actor),
            )
        return {"job": str(job)}

    @app.get("/desk/queue", dependencies=auth)
    def page_queue(
        actor: Annotated[str, Depends(officer)],
        q: Annotated[str, Query(max_length=128)] = "",
        stage: Annotated[int, Query(ge=0, le=4)] = 0,
        page: Annotated[int, Query(ge=1, le=1000000)] = 1,
        order: Literal["newest", "oldest", "elapsed"] = "newest",
        source: Literal["all", "manual", "eval", "sample"] = "all",
        decision: Literal["all", "query", "approve", "reject", "partial"] = "all",
        flagged: bool = False,
        checks: bool = False,
        owner: Literal["all", "mine", "free"] = "all",
    ) -> dict[str, Any]:
        if actor == viewer:
            source = "sample"
            owner = "all"
        with psycopg.connect(row_factory=dict_row) as db:
            row = db.execute(
                """WITH selected AS (
              SELECT job,claim_id,status,source,created_at,reviewed_at,
                assigned_to,ownership,review_state,ready_at,processing_started,
                (SELECT p.stage FROM app.processing_event p
                 WHERE p.job=eval_intake.job
                 ORDER BY revision DESC,attempt DESC,at DESC LIMIT 1) AS live_stage,
                received_at,
              (SELECT state FROM app.reassessment r WHERE r.job=eval_intake.job
                ORDER BY revision DESC LIMIT 1) AS refresh_state,
              coalesce((SELECT max(revision) FROM app.reassessment r
                  WHERE r.job=eval_intake.job),0) AS revision,
              assessment->'result'->>'decision' AS decision,
              assessment->'result'->>'payable_amount' AS payable,
              assessment->'result'->'fraud_flags' AS flags,
              assessment->'reasons' AS reasons,
              assessment#>>'{result,fields,patient_name}' AS patient,
              coalesce(assessment#>>'{result,fields,hospital_name}',
                assessment#>>'{result,fields,hospital}') AS hospital,
              assessment#>>'{result,fields,total_billed}' AS billed,
              request->>'policy_number' AS policy_number,
              round(extract(epoch FROM
                 coalesce(reviewed_at,now())-created_at)) AS seconds,
              CASE WHEN reviewed_at IS NOT NULL THEN 3 WHEN status='ready' THEN 1
                   WHEN status='failed' THEN 4 ELSE 2 END AS bucket
              FROM app.eval_intake WHERE (%s='all' OR source=%s)
              AND (%s='all' OR (%s='mine' AND assigned_to=%s) OR
              (%s='free' AND assigned_to IS NULL AND reviewed_at IS NULL AND
                status='ready' AND source!='eval'))
              AND strpos(lower(claim_id),lower(%s))>0
              AND (%s='all' OR assessment->'result'->>'decision'=%s)
              AND (NOT %s OR jsonb_array_length(assessment->'result'->'fraud_flags')>0)
              AND (NOT %s OR jsonb_array_length(assessment->'reasons')>0)
            ), page_rows AS (
              SELECT *,row_number() OVER (ORDER BY
              CASE WHEN %s='elapsed' THEN seconds END DESC,
              CASE WHEN %s='oldest' THEN created_at END ASC,
              created_at DESC,job) AS row_index
              FROM selected WHERE %s=0 OR bucket=%s ORDER BY row_index
              LIMIT 12 OFFSET %s
            )
            SELECT ARRAY[count(*),count(*) FILTER(WHERE bucket=1),
             count(*) FILTER(WHERE bucket=2),count(*) FILTER(WHERE bucket=3),
             count(*) FILTER(WHERE bucket=4)] AS counts,
             count(*) FILTER(WHERE bucket=1 AND assigned_to IS NULL AND
                source!='eval') AS unassigned,
             count(*) FILTER(WHERE bucket=1 AND assigned_to IS NOT NULL) AS assigned,
             (SELECT jsonb_object_agg(label,n) FROM (
               SELECT CASE WHEN refresh_state='queued' THEN 'Reassessment queued'
                 WHEN status='queued' THEN 'Received'
                 WHEN received_at IS NULL AND status='processing'
                   THEN 'Document ingestion'
                 ELSE coalesce(live_stage,'Awaiting worker') END AS label,count(*) n
               FROM selected WHERE status IN ('queued','processing')
                  OR refresh_state IN ('queued','processing') GROUP BY 1
             ) activity) AS activity,
             count(*) FILTER(WHERE review_state='awaiting evidence') AS waiting,
             count(*) FILTER(WHERE review_state='pending senior review') AS escalated,
             round(avg(extract(epoch FROM ready_at-processing_started))
                FILTER(WHERE processing_started IS NOT NULL)) AS processing_seconds,
             count(*) FILTER(WHERE refresh_state IN ('queued','processing')) AS
                refreshing,
             count(*) FILTER(WHERE jsonb_array_length(flags)>0) AS flagged,
             count(*) FILTER(WHERE decision='query') AS queries,
             count(*) FILTER(WHERE bucket=1 AND jsonb_array_length(reasons)>0)
                AS pending_checks,
             count(*) FILTER(WHERE bucket=1 AND jsonb_array_length(flags)>0)
                AS pending_flags,
             count(*) FILTER(WHERE bucket=1 AND decision='query') AS pending_queries,
             jsonb_build_object(
               'approve',count(*) FILTER(WHERE decision='approve'),
               'partial',count(*) FILTER(WHERE decision='partial'),
               'reject',count(*) FILTER(WHERE decision='reject'),
               'query',count(*) FILTER(WHERE decision='query')
             ) AS distribution,
             sum(billed::numeric) AS billed_total,
             sum(payable::numeric) AS payable_total,
             round(avg(seconds) FILTER(WHERE bucket=3)) AS average,
             coalesce((SELECT jsonb_agg((to_jsonb(p)-'bucket'-'row_index') ||
                 jsonb_build_object('officer_decision',review.decision,'_coverage',(
                  SELECT e.assessment - 'documents' FROM app.eval_intake e
                  WHERE e.job=p.job AND p.decision='approve')) ORDER BY p.row_index)
                 FROM page_rows p LEFT JOIN (
                   SELECT DISTINCT ON (job) job,detail#>>'{after,decision}' AS decision
                   FROM app.claim_audit WHERE event='review' AND NOT %s
                   AND job IN (SELECT job FROM page_rows) ORDER BY job,id DESC
                 ) review ON review.job=p.job),
              '[]'::jsonb) AS rows FROM selected""",
                (
                    source,
                    source,
                    owner,
                    owner,
                    actor,
                    owner,
                    q.strip(),
                    decision,
                    decision,
                    flagged,
                    checks,
                    order,
                    order,
                    stage,
                    stage,
                    (page - 1) * 12,
                    actor == viewer,
                ),
            ).fetchone()
            assert row is not None
            if actor != viewer:
                row["senior"] = senior(actor)
                row["profile"] = profiles.get(actor, [actor, "Claims Officer"])
            row["operator"] = actor != viewer and actor in os.getenv(
                "CLAIMIQ_REASSESS_OPERATORS", ""
            ).split(",")
            for entry in row["rows"]:
                if actor == viewer:
                    for key in (
                        "assigned_to",
                        "ownership",
                        "review_state",
                        "refresh_state",
                    ):
                        entry.pop(key, None)
                    entry.pop("policy_number", None)
                    entry.pop("officer_decision", None)
                entry["eligible_in_full"] = eligible_in_full(
                    entry.pop("_coverage", None)
                )
            if actor == viewer:
                for key in (
                    "unassigned",
                    "assigned",
                    "refreshing",
                    "waiting",
                    "escalated",
                    "processing_seconds",
                ):
                    row.pop(key, None)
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

    @app.post("/desk/reassess", status_code=202)
    def reassess(
        data: Refresh, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, int]:
        return enqueue(data, actor)

    @app.get("/desk/reassess/{token}", dependencies=auth)
    def progress(
        token: UUID, actor: Annotated[str, Depends(officer)]
    ) -> list[dict[str, Any]]:
        with psycopg.connect(row_factory=dict_row) as db:
            return db.execute(
                """SELECT job,state,attempts FROM app.reassessment
                WHERE token=%s AND actor=%s""",
                (token, actor),
            ).fetchall()

    @app.get("/desk/{job}", dependencies=auth)
    def detail(job: UUID, actor: Annotated[str, Depends(officer)]) -> dict[str, Any]:
        with psycopg.connect(row_factory=dict_row) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            row = db.execute(
                """SELECT job,claim_id,status,source,assessment,reviewed_at,
                request->'network' AS intake_network,
                assigned_to,assigned_at,ownership,review_state,created_at,
                processing_started,ready_at,received_at,
                coalesce((SELECT max(revision) FROM app.reassessment r
                 WHERE r.job=eval_intake.job AND state='ready'),0) successful_revision,
                (SELECT jsonb_agg(jsonb_build_object('stage',p.stage,'at',p.at,
                    'revision',p.revision,'attempt',p.attempt)
                    ORDER BY p.revision,p.attempt,p.at)
                 FROM app.processing_event p WHERE p.job=eval_intake.job) AS events,
                request->>'policy_number' AS policy_number, attempts,
                CASE WHEN status='processing' AND attempts=0 THEN 'queued'
                     ELSE status END AS processing_stage
                FROM app.eval_intake WHERE job=%s""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(404)
            if row.get("assessment"):
                row["assessment"].pop("terms_snapshot", None)
            row["eligible_in_full"] = (
                eligible_in_full(row.get("assessment"))
                and row["assessment"]["result"]["decision"] == "approve"
            )
            if row.get("assessment") and "policy_rules" not in row["assessment"]:
                row["assessment"]["historical_network"] = row.get("intake_network")
            row.pop("intake_network", None)
            row["name_check"] = bool(
                actor != viewer
                and row.get("assessment")
                and spelling_only(row["assessment"])
            )
            row["can_submit"] = (
                row["source"] == "manual" and os.getenv("STARR_ENABLE_SUBMIT") == "true"
            )
            if actor == viewer:
                for key in ("assigned_to", "assigned_at", "ownership", "review_state"):
                    row.pop(key, None)
                row.pop("policy_number", None)
                if row.get("assessment"):
                    row["assessment"].pop("confirmed", None)
                    row["assessment"].pop("provenance", None)
                row["audit"] = []
                return row
            row["inactive_hours"] = int(os.getenv("CLAIMIQ_INACTIVE_HOURS") or "24")
            row["mine"] = row.get("assigned_to") == actor
            row["senior"] = senior(actor)
            row["roster"] = {u: profiles.get(u, [u])[0] for u in users if u != viewer}
            row["officer_roles"] = {
                u: "senior" if senior(u) else "officer" for u in row["roster"]
            }
            row["operator"] = actor in os.getenv(
                "CLAIMIQ_REASSESS_OPERATORS", ""
            ).split(",")
            row["history"] = db.execute(
                """SELECT revision,previous,actor,requested,started,
                attempts,finished,state,payload->'receipt' AS receipt,
                payload->'request'->'network' AS network,
                payload->'request'->>'scope' AS scope,
                payload->'request'->>'reason' AS reason,
                payload->'request'->>'trigger' AS trigger,prior->'result' AS before,
                prior->'policy_rules' AS prior_policy_rules,
                prior->'workflow'->>'version' AS rules,
                prior->'documents'->>'revision' AS extraction,
                prior->'citations' AS citations,payload->'request'->'edit' AS edit,
                prior->'reasons' AS prior_reasons,prior->'ledger' AS prior_ledger,
                payload->'retired' AS retired,
                (SELECT jsonb_agg(p->'page') FROM
                jsonb_array_elements(prior#>'{documents,pages}') p
                WHERE p->'ordinal'=payload#>'{receipt,replaces}') AS retired_pages,
                payload->'before' AS prior_value
                FROM app.reassessment WHERE job=%s ORDER BY revision DESC""",
                (job,),
            ).fetchall()
            row["audit"] = db.execute(
                """SELECT id,actor,event,at,detail FROM app.claim_audit
                WHERE job=%s ORDER BY id""",
                (job,),
            ).fetchall()
            if row.get("assigned_to") and not row.get("reviewed_at"):
                activity = db.execute(
                    """SELECT now()-greatest(assigned_at,
                    (SELECT max(at) FROM app.claim_audit WHERE job=%s AND actor=%s))
                    >=make_interval(hours=>%s) AS inactive
                    FROM app.eval_intake WHERE job=%s""",
                    (job, row["assigned_to"], row["inactive_hours"], job),
                ).fetchone()
                row["inactive"] = row["assigned_to"] not in users or bool(
                    activity and activity["inactive"]
                )
            return row

    @app.get("/desk/{job}/original", dependencies=auth)
    def original(
        job: UUID, index: int, revision: int, file: bool = False, digest: str = ""
    ) -> Response:
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT assessment->'citations',
                coalesce((SELECT max(revision) FROM app.reassessment r
                WHERE r.job=e.job AND state='ready'),0)
                FROM app.eval_intake e WHERE job=%s""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(404)
            if revision != row[1]:
                row = db.execute(
                    """SELECT prior->'citations' FROM app.reassessment
                    WHERE job=%s AND previous=%s ORDER BY revision LIMIT 1""",
                    (job, revision),
                ).fetchone()
            if not row or not row[0] or not 0 <= index < len(row[0]):
                raise HTTPException(404)
            ref = row[0][index]
        if not ref.get("version"):
            raise HTTPException(404)
        try:
            result = httpx.post(
                service("DOCUMENT") + "/internal/original",
                params={"file": file},
                json={
                    k: ref.get(k, "") for k in ("plan", "version", "clause", "quote")
                },
                headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
                timeout=30,
                trust_env=False,
            )
            result.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(404, "Verified policy unavailable") from None
        if file and hashlib.sha256(result.content).hexdigest() != digest:
            raise HTTPException(409)
        return Response(
            result.content,
            media_type="application/pdf" if file else "application/json",
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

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

    @app.post("/desk/{job}/member", dependencies=auth, include_in_schema=False)
    def member(job: UUID, response: Response) -> dict[str, str]:
        """Officer-initiated comparison only. Never accept a caller-supplied policy."""
        response.headers["Cache-Control"] = "no-store"
        with psycopg.connect(connect_timeout=4) as db:
            row = db.execute(
                """SELECT request->>'policy_number' FROM app.eval_intake
                   WHERE job=%s AND status='ready'""",
                (job,),
            ).fetchone()
        if not row or not row[0]:
            raise HTTPException(404)
        try:
            with httpx.Client(timeout=90, trust_env=False) as client:
                policy = call(
                    client, "INTEGRATION", "/internal/lookup", {"policy_number": row[0]}
                )
            if policy.get("PolicyNumber") != row[0] or not policy.get("MemberName"):
                raise ValueError("Invalid member")
            return {
                "name": str(policy["MemberName"]),
                "age": str(policy.get("Age") or ""),
            }
        except (ValueError, httpx.HTTPError):
            raise HTTPException(503, "Member record unavailable") from None

    @app.post("/desk/{job}/name-read/{ordinal}/{page}/{line}", dependencies=auth)
    async def reread(
        job: UUID, ordinal: int, page: int, line: int, revision: str | None = None
    ) -> dict[str, str]:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(280, connect=4), trust_env=False
            ) as client:
                response = await client.post(
                    service("DOCUMENT")
                    + f"/internal/name-read/{job}/{ordinal}/{page}/{line}",
                    params={"revision": revision} if revision else {},
                    headers={"X-Intake-Key": os.environ["INTAKE_KEY"]},
                )
                response.raise_for_status()
                return {"transcription": str(response.json()["transcription"])}
        except (httpx.HTTPError, ValueError, KeyError):
            raise HTTPException(503, "Check the source image manually") from None

    @app.post("/desk/{job}/review")
    def review(
        job: UUID, action: Action, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, bool]:
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT assessment,assigned_to,ownership,review_state,
                extract(epoch FROM clock_timestamp()-assigned_at)::int FROM
                app.eval_intake
                WHERE job=%s AND source!='eval' AND status='ready' AND reviewed_at
                IS NULL
                FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(409, "Already reviewed or not ready")
            authorize(row[1], row[2], actor, action.ownership)
            if (
                row[3] in ("pending senior review", "awaiting evidence")
                or 100 % Decimal(str(action.payable_amount)).as_integer_ratio()[1] != 0
            ):
                raise HTTPException(
                    422, "Resolve outstanding requests and use paise precision"
                )
            current_revision = db.execute(
                """SELECT revision,state FROM app.reassessment
                   WHERE job=%s ORDER BY revision DESC LIMIT 1""",
                (job,),
            ).fetchone()
            if (current_revision or (0, "ready")) != (action.revision, "ready"):
                raise HTTPException(409, "Refresh the recommendation before review")
            prior = row[0]["result"]
            amount = Decimal(str(action.payable_amount))
            billed = Decimal(str(prior["fields"]["total_billed"] or 0))
            spelling = spelling_only(row[0])
            if (
                spelling
                and action.decision in {"approve", "partial"}
                and not action.name_verified
            ):
                raise HTTPException(422, "Confirm identity before paying")
            ceiling = (
                Decimal(str(prior["payable_amount"]))
                if spelling or eligible_in_full(row[0])
                else billed
            )
            if (
                not action.reason.strip()
                or amount > ceiling
                or (action.decision == "reject" and amount != 0)
                or (action.decision == "approve" and (amount != ceiling or amount == 0))
                or (action.decision == "partial" and not 0 < amount < billed)
            ):
                raise HTTPException(422, "Check reason and amount against billed total")
            db.execute(
                "UPDATE app.eval_intake SET reviewed_at=now(),review_state='reviewed'"
                " WHERE job=%s",
                (job,),
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES (%s,%s,'review',%s)""",
                (
                    job,
                    actor,
                    Jsonb(
                        {
                            "review_seconds": row[4],
                            "before": prior,
                            "after": action.model_dump(),
                        }
                    ),
                ),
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
