import json
import os
from collections.abc import Callable
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field


def senior(actor: str) -> bool:
    return (
        actor != "sample-viewer"
        and json.loads(os.getenv("CLAIMIQ_OFFICER_ROLES") or "{}").get(actor)
        == "senior"
    )


def authorize(
    owner: str | None,
    version: int,
    actor: str,
    expected: int | None,
    bulk: bool = False,
) -> None:
    if actor == "sample-viewer" or (bulk and not senior(actor)):
        raise HTTPException(403)
    if version != expected or (not bulk and owner != actor):
        raise HTTPException(
            409, "Assignment changed. Refresh to see the current owner."
        )


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal[
        "start",
        "release",
        "handover",
        "escalate",
        "reassign",
        "request",
        "resolve",
        "accept",
    ]
    request_id: int | None = Field(default=None, gt=0)
    ownership: int = Field(ge=0)
    revision: int = Field(ge=0)
    target: str | None = None
    reason: str = Field(default="", max_length=500)


def mount_operations(
    app: FastAPI,
    officer: Callable[..., str],
    users: dict[str, str],
    profiles: dict[str, list[str]],
) -> None:
    roles = json.loads(os.getenv("CLAIMIQ_OFFICER_ROLES") or "{}")
    if (
        not isinstance(roles, dict)
        or any(role not in ("senior", "officer") for role in roles.values())
        or int(os.getenv("CLAIMIQ_INACTIVE_HOURS") or "24") < 1
        or int(os.getenv("CLAIMIQ_REVIEW_SLA_HOURS") or "0") < 0
    ):
        raise ValueError("Invalid officer role or timing configuration")
    roster = {
        u: {"name": profiles.get(u, [u])[0], "senior": senior(u)}
        for u in users
        if u != "sample-viewer"
    }

    @app.get("/desk/operations")
    def metrics(
        actor: Annotated[str, Depends(officer)], team: bool = False
    ) -> dict[str, Any]:
        if team and not senior(actor):
            raise HTTPException(403)
        sla = int(os.getenv("CLAIMIQ_REVIEW_SLA_HOURS") or "0")
        with psycopg.connect(row_factory=dict_row) as db:
            rows = db.execute(
                METRICS, (list(roster) if team else [actor], sla or None)
            ).fetchall()
        return {
            "senior": senior(actor),
            "rows": rows,
            "roster": roster,
            "sla_hours": sla or None,
        }

    @app.post("/desk/{job}/assignment")
    def transition(
        job: UUID, data: Transition, actor: Annotated[str, Depends(officer)]
    ) -> dict[str, int]:
        op = data.action
        if op in ("reassign", "accept") and not senior(actor):
            raise HTTPException(403)
        if op not in ("start", "accept") and not data.reason:
            raise HTTPException(422, "A reason is required")
        with psycopg.connect() as db:
            row = db.execute(
                """SELECT assigned_to,ownership,review_state FROM app.eval_intake
                WHERE job=%s AND source IN ('manual','sample') AND reviewed_at IS NULL
                AND status='ready' FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row or row[1] != data.ownership:
                raise HTTPException(409, "Claim changed. Refresh the claim.")
            owner, version, state = row
            last = db.execute(
                """SELECT revision,state FROM app.reassessment WHERE job=%s
                ORDER BY revision DESC LIMIT 1""",
                (job,),
            ).fetchone() or (0, "ready")
            if last[0] != data.revision or last[1] in ("queued", "processing"):
                raise HTTPException(409, "Assessment changed or processing")
            target: str | None
            if op == "start":
                if owner:
                    raise HTTPException(409, "Claim already assigned")
                target = actor
            elif op == "reassign":
                target = data.target
            else:
                authorize(owner, version, actor, data.ownership)
                if state == "pending senior review" and op != "accept":
                    raise HTTPException(409, "Accept the escalation first")
                if op == "accept" and state != "pending senior review":
                    raise HTTPException(409)
                target = (
                    None
                    if op == "release"
                    else actor
                    if op in ("request", "resolve", "accept")
                    else data.target
                )
            if op != "release" and (
                target not in roster
                or (target == owner and op not in ("request", "resolve", "accept"))
                or (op == "escalate" and not senior(target or ""))
            ):
                raise HTTPException(422, "Choose an eligible officer")
            next_state = {
                "request": "awaiting evidence",
                "escalate": "pending senior review",
                "release": None,
            }.get(op, "under review")
            open_ids = {
                r[0]
                for r in db.execute(
                    """SELECT a.id FROM app.claim_audit a
                WHERE a.job=%s AND a.event='request' AND NOT EXISTS
                (SELECT 1 FROM app.claim_audit b WHERE b.job=a.job AND b.event='resolve'
                AND b.detail->>'request_id'=a.id::text)""",
                    (job,),
                ).fetchall()
            }
            if op == "resolve":
                if (
                    data.request_id is None
                    or data.request_id not in open_ids
                    or last[1] != "ready"
                ):
                    raise HTTPException(
                        409, "Check the active request and latest assessment"
                    )
                open_ids.remove(data.request_id)
            if open_ids and next_state != "pending senior review":
                next_state = "awaiting evidence"
            db.execute(
                """UPDATE app.eval_intake SET assigned_to=%s,ownership=ownership+1,
                assigned_at=CASE WHEN %s THEN assigned_at WHEN %s THEN NULL ELSE
                clock_timestamp() END,
                review_state=%s WHERE job=%s""",
                (target, target == owner, target is None, next_state, job),
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES(%s,%s,%s,%s)""",
                (
                    job,
                    actor,
                    op,
                    Jsonb(
                        {
                            **data.model_dump(),
                            "from": owner,
                            "target": target,
                            "state": next_state,
                        }
                    ),
                ),
            )
        return {"ownership": version + 1}


# Intervals are mutually exclusive per job. Attribute elapsed time to the
# actual holder even when a different officer eventually completes the review.
METRICS = """
WITH staff AS (SELECT unnest(%s::text[]) officer),
config AS (SELECT %s::int sla),
open_requests AS (
 SELECT a.job,count(*) requests FROM app.claim_audit a
 WHERE a.event='request' AND NOT EXISTS (
 SELECT 1 FROM app.claim_audit b WHERE b.job=a.job AND b.event='resolve'
 AND b.detail->>'request_id'=a.id::text) GROUP BY a.job
), work AS (
 SELECT assigned_to officer,count(*) assigned, sum(coalesce(requests,0)) outstanding,
 count(*) FILTER(WHERE now()-ready_at>make_interval(hours=>sla)) overdue
 FROM app.eval_intake LEFT JOIN open_requests USING(job) CROSS JOIN config
 WHERE reviewed_at IS NULL AND assigned_to IS NOT NULL GROUP BY assigned_to
), changes AS (
 SELECT job,detail->>'target' officer,at,
 lead(at,1,now()) OVER(PARTITION BY job ORDER BY id) stop,
 coalesce(detail->>'state',CASE WHEN event='request' THEN 'awaiting evidence'
 WHEN event='escalate' THEN 'pending senior review'
 WHEN event NOT IN ('review','release') THEN 'under review' END) phase
 FROM app.claim_audit WHERE event IN ('start','release','handover','escalate',
 'reassign','accept','request','resolve','review')
), intervals AS (
 SELECT job,officer,phase,extract(epoch FROM stop-at) elapsed,
 coalesce((SELECT sum(extract(epoch FROM least(stop,coalesce(finished,now()))
 -greatest(at,requested))) FROM app.reassessment r WHERE r.job=c.job
 AND requested<stop AND coalesce(finished,now())>at),0) automated
 FROM changes c WHERE officer IS NOT NULL AND stop>=at
), elapsed AS (
 SELECT officer,job,
 sum(greatest(0,elapsed-automated)) FILTER(WHERE phase='under review') human,
 sum(greatest(0,elapsed-automated)) FILTER(WHERE phase='awaiting evidence') waiting
 FROM intervals GROUP BY officer,job
), timing AS (
 SELECT officer,round(avg(human)) human_seconds, round(sum(waiting)) waiting_seconds
 FROM elapsed GROUP BY officer
), reviews AS (
 SELECT actor officer,count(*) completed,
 round(avg(extract(epoch FROM reviewed_at-created_at))) mean_turnaround,
 round(percentile_cont(0.5) WITHIN GROUP
 (ORDER BY extract(epoch FROM reviewed_at-created_at))) median_turnaround,
 round(avg(extract(epoch FROM ready_at-processing_started))
 FILTER(WHERE ready_at>=processing_started)) processing_seconds,
 count(*) FILTER(WHERE reviewed_at-ready_at>make_interval(hours=>sla)) late,
 count(*) FILTER(WHERE detail#>>'{after,decision}'<>detail#>>'{before,decision}'
 OR (detail#>>'{after,payable_amount}')::numeric <>
 (detail#>>'{before,payable_amount}')::numeric) overrides
 FROM app.claim_audit JOIN app.eval_intake USING(job) CROSS JOIN config
 WHERE event='review' GROUP BY actor
), events AS (
 SELECT actor officer,count(*) FILTER(WHERE event='request') requests,
 count(*) FILTER(WHERE event='escalate') escalations,
 count(*) FILTER(WHERE event IN ('individual','correction','bulk','evidence')) refreshes
 FROM app.claim_audit GROUP BY actor
)
SELECT officer,coalesce(assigned,0) pending,coalesce(completed,0) completed,
 mean_turnaround,median_turnaround,human_seconds,waiting_seconds,processing_seconds,
 coalesce(escalations,0) escalations,coalesce(requests,0) requests,
 coalesce(outstanding,0) outstanding,coalesce(refreshes,0) refreshes,
 coalesce(overrides,0) overrides, round(100.0*overrides/nullif(completed,0),1) rate,
 CASE WHEN sla IS NOT NULL THEN coalesce(overdue,0) END overdue,
 CASE WHEN sla IS NOT NULL THEN coalesce(late,0) END late
 FROM staff LEFT JOIN work USING(officer) LEFT JOIN reviews USING(officer)
 LEFT JOIN events USING(officer) LEFT JOIN timing USING(officer)
 CROSS JOIN config ORDER BY officer
"""
