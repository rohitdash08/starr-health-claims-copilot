"""Officer requests are serialized on the claim. Never mutate evaluation jobs."""

import hashlib
import os
import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid5

import httpx
import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from .operations import authorize

Record = dict[str, Any]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Edit(Input):
    ordinal: int = Field(ge=0)
    page: int = Field(ge=1)
    line: int = Field(ge=0)
    field: Literal[
        "patient_name",
        "age",
        "diagnosis",
        "admission_date",
        "discharge_date",
        "total_billed",
    ]
    value: str = Field(min_length=1, max_length=300)

    @field_validator("value")
    @classmethod
    def valid(cls, v: str, info: Any) -> str:
        field = info.data.get("field", "")
        if not v.isprintable():
            raise ValueError("Invalid text")
        if field.endswith("_date"):
            if date.fromisoformat(v).isoformat() != v:
                raise ValueError("Invalid date")
        elif field == "total_billed":
            if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", v) or Decimal(v) <= 0:
                raise ValueError("Invalid amount")
            return format(Decimal(v), ".2f")
        elif field == "age":
            if not re.fullmatch("[0-9]{1,3}", v) or int(v) > 130:
                raise ValueError("Invalid age")
        elif not any(c.isalpha() for c in v):
            raise ValueError("Expected text")
        return v


class Addition(Input):
    category: Literal[
        "identity",
        "clinical",
        "supporting",
        "supplementary invoice",
        "replacement invoice",
        "clarification",
    ]
    replaces: int | None = Field(default=None, ge=0)
    confirmed: StrictBool = False
    notes: str = Field(default="", max_length=500)
    names: list[str] = Field(min_length=1, max_length=64)
    files: list[str] = Field(min_length=1, max_length=64)


class Refresh(Input):
    network: StrictBool | None = None
    retain_original: StrictBool = False
    team: StrictBool = False
    ownership: dict[UUID, int] = Field(default_factory=dict)
    addition: Addition | None = None
    token: UUID
    jobs: dict[UUID, int] = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)
    scope: Literal["adjudication", "full", "evidence"] = "adjudication"
    finalized: StrictBool = False
    edit: Edit | None = None


def locate(docs: Record, edit: Record) -> Record:
    hits: list[Record] = [
        f
        for p in docs["pages"]
        if (p["ordinal"], p["page"]) == (edit["ordinal"], edit["page"])
        for f in p["fields"]
        if (f["field"], f["line"]) == (edit["field"], edit["line"])
        and 0 <= f["line"] < len(p["lines"])
    ]
    if len(hits) != 1:
        raise ValueError("Evidence changed")
    return hits[0]


def enqueue(data: Refresh, actor: str) -> dict[str, int]:
    bulk = data.team or len(data.jobs) > 1
    if data.network is not None and (bulk or data.addition or data.retain_original):
        raise HTTPException(422)
    if bulk and (data.finalized or data.edit):
        raise HTTPException(422)
    if (data.scope == "evidence") != bool(data.addition):
        raise HTTPException(422)
    if data.addition:
        a = data.addition
        if a.category == "replacement invoice":
            if not a.confirmed or a.replaces is None or len(a.files) != 1:
                raise HTTPException(422, "Confirm one replacement and its original")
        elif a.replaces is not None or a.confirmed:
            raise HTTPException(422, "Only a replacement may retire an invoice")
        if (
            bulk
            or data.edit
            or len(a.names) != len(a.files)
            or any(
                not n.isprintable() or not n.strip() or len(n) > 255 for n in a.names
            )
        ):
            raise HTTPException(422)
        if sum(map(len, a.files)) > 112_000_000:
            raise HTTPException(413)
    answer = {}
    body = data.model_dump(mode="json", exclude={"addition"})
    if data.network is None:
        body.pop("network")
    if data.addition:
        body["addition"] = {
            **data.addition.model_dump(exclude={"files"}),
            "hashes": [
                hashlib.sha256(x.encode()).hexdigest() for x in data.addition.files
            ],
        }
    body["trigger"] = (
        "evidence"
        if data.addition
        else "correction"
        if data.edit or data.network is not None
        else "bulk"
        if bulk
        else "individual"
    )
    with psycopg.connect() as db:
        for job, expected in sorted(data.jobs.items()):
            row = db.execute(
                """SELECT assessment,reviewed_at,source,assigned_to,
                ownership,review_state FROM app.eval_intake
              WHERE job=%s AND status='ready' AND source IN ('manual','sample')
              FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(409)
            if data.network is not None and row[2] != "manual":
                raise HTTPException(403)
            if data.addition and row[2] != "manual":
                raise HTTPException(403)
            if (row[2] == "sample" or data.finalized) and actor not in os.getenv(
                "CLAIMIQ_REASSESS_OPERATORS", ""
            ).split(","):
                raise HTTPException(403)
            old = db.execute(
                "SELECT revision,actor,payload FROM app.reassessment "
                "WHERE job=%s AND token=%s",
                (job, data.token),
            ).fetchone()
            if old:
                if old[1] != actor or old[2]["request"] != body:
                    raise HTTPException(409)
                answer[str(job)] = old[0]
                continue
            if data.finalized and not row[1]:
                raise HTTPException(409)
            if row[5] == "pending senior review":
                raise HTTPException(409)
            authorize(
                row[3] if not data.finalized else actor,
                row[4],
                actor,
                data.ownership.get(job),
                bulk,
            )
            if not data.finalized and (
                row[1]
                or db.execute(
                    "SELECT 1 FROM app.claim_audit WHERE job=%s "
                    "AND event IN ('review','core')",
                    (job,),
                ).fetchone()
            ):
                raise HTTPException(409)
            last = db.execute(
                """SELECT revision,state,payload,previous FROM app.reassessment
                WHERE job=%s ORDER BY revision DESC LIMIT 1""",
                (job,),
            ).fetchone()
            if expected != (last[0] if last else 0) or (
                last and last[1] in ("queued", "processing")
            ):
                raise HTTPException(409)
            previous = (last[0] if last[1] == "ready" else last[3]) if last else 0
            successful = (
                db.execute(
                    "SELECT payload FROM app.reassessment WHERE job=%s AND revision=%s",
                    (job, previous),
                ).fetchone()
                if previous
                else None
            )
            edits = successful[0]["edits"] if successful else {}
            batches = list(successful[0].get("batches", [])) if successful else []
            retired = list(successful[0].get("retired", [])) if successful else []
            if data.retain_original and (
                bulk
                or data.addition
                or data.edit
                or data.scope != "full"
                or not last
                or last[1] != "failed"
                or (last[2].get("receipt") or {}).get("replaces") is None
            ):
                raise HTTPException(422, "Only a failed replacement can be withdrawn")
            if data.addition and data.addition.replaces is not None:
                target = data.addition.replaces
                kinds = {
                    p["kind"]
                    for p in row[0]["documents"]["pages"]
                    if p["ordinal"] == target
                }
                if kinds != {"bill"} or target in retired:
                    raise HTTPException(422, "Select an active invoice-only file")
                retired.append(target)
            receipt = None
            if (
                data.addition
                and last
                and last[1] == "failed"
                and last[2].get("receipt")
            ):
                raise HTTPException(409, "Retry outstanding evidence first")
            if data.addition:
                from .assess import call

                # A lost Claims transaction can safely recover the same Document batch.
                batch = str(uuid5(job, "".join(body["addition"]["hashes"])))
                if batch in batches:
                    raise HTTPException(409, "Duplicate supporting documents")

                try:
                    with httpx.Client(timeout=90, trust_env=False) as client:
                        receipt = call(
                            client,
                            "DOCUMENT",
                            f"/internal/support/{job}/{batch}",
                            {"files": data.addition.files},
                        )
                    if len(receipt["ordinals"]) != len(data.addition.files):
                        raise ValueError
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    raise HTTPException(
                        code if code in (409, 413, 422) else 502,
                        "Check duplicate or invalid evidence",
                    ) from None
                except (ValueError, KeyError, httpx.HTTPError):
                    raise HTTPException(
                        502, "Receipt unresolved. Retry with the same token."
                    ) from None
                receipt.update(body["addition"])
                batches.append(batch)
            elif last and last[1] == "failed" and last[2].get("receipt"):
                if data.scope != "full":
                    raise HTTPException(409, "Re-extract to retry outstanding evidence")
                batches = last[2]["batches"]
                receipt = dict(last[2]["receipt"])
                if data.retain_original:
                    receipt["withdrawn_target"] = receipt.pop("replaces")
                    receipt["category"] = "replacement withdrawn"
                else:
                    retired = last[2].get("retired", retired)
            payload: Record = {
                "request": body,
                "retired": retired,
                "edits": {
                    key: value
                    for key, value in edits.items()
                    if value["ordinal"] not in retired
                },
                "batches": batches,
                "receipt": receipt,
            }
            if data.edit:
                e = data.edit.model_dump()
                try:
                    original = locate(row[0]["documents"], e)["value"]
                except (ValueError, KeyError, IndexError):
                    raise HTTPException(409) from None
                if e["field"] in {"admission_date", "discharge_date"}:
                    dates = {**row[0]["result"]["fields"], e["field"]: e["value"]}
                    if (
                        dates.get("admission_date")
                        and dates.get("discharge_date")
                        and dates["admission_date"] > dates["discharge_date"]
                    ):
                        raise HTTPException(422, "Discharge precedes admission")
                key = ":".join(str(e[k]) for k in ("ordinal", "page", "line", "field"))
                payload["before"] = edits.get(key, {}).get("value", original)
                if e["ordinal"] in retired:
                    raise HTTPException(409, "Cannot correct a superseded document")
                payload["edits"][key] = {**e, "original": original}
            answer[str(job)] = expected + 1
            db.execute(
                """INSERT INTO app.reassessment
               (job,revision,previous,token,actor,payload,prior)
               VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (
                    job,
                    expected + 1,
                    previous,
                    data.token,
                    actor,
                    Jsonb(payload),
                    Jsonb(row[0]),
                ),
            )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
                VALUES(%s,%s,%s,%s)""",
                (
                    job,
                    actor,
                    body["trigger"],
                    Jsonb(
                        {
                            "revision": expected + 1,
                            "reason": data.reason,
                            "change": body["edit"],
                            "network": data.network,
                            "prior_value": payload.get("before"),
                        }
                    ),
                ),
            )
    return answer
