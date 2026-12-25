"""Officer requests are serialized on the claim. Never mutate evaluation jobs."""

import os
import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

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
            if (
                date.fromisoformat(v).isoformat() != v
                or date.fromisoformat(v) > date.today()
            ):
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


class Refresh(Input):
    token: UUID
    jobs: dict[UUID, int] = Field(min_length=1, max_length=20)
    reason: str = Field(min_length=1, max_length=500)
    scope: Literal["adjudication", "full"] = "adjudication"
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
    bulk = len(data.jobs) > 1
    if bulk and (data.finalized or data.edit):
        raise HTTPException(422)
    answer = {}
    body = data.model_dump(mode="json")
    body["trigger"] = "correction" if data.edit else "bulk" if bulk else "individual"
    with psycopg.connect() as db:
        for job, expected in sorted(data.jobs.items()):
            row = db.execute(
                """SELECT assessment,reviewed_at,source FROM app.eval_intake
              WHERE job=%s AND status='ready' AND source IN ('manual','sample')
              FOR UPDATE""",
                (job,),
            ).fetchone()
            if not row:
                raise HTTPException(409)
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
            edits = last[2]["edits"] if last else {}
            payload = {"request": body, "edits": edits}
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
                edits[key] = {**e, "original": original}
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
                            "prior_value": payload.get("before"),
                        }
                    ),
                ),
            )
    return answer
