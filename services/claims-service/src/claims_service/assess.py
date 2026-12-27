"""Durable, leased stage after receipt. No settlement capability."""

import logging
import os
import re
import time
from collections.abc import Callable
from copy import deepcopy
from typing import Any, Literal
from uuid import UUID

import httpx
import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .revisions import locate


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    patient_name: str | None
    admission_date: str | None
    discharge_date: str | None
    diagnosis: str | None
    total_billed: float | None = Field(ge=0)


class Result(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    claim_type: Literal["inpatient", "daycare"]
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


def recorder(job: UUID, revision: int, attempt: int) -> Callable[[str], None]:
    def mark(stage: str) -> None:
        with psycopg.connect() as db:
            db.execute(
                """INSERT INTO app.processing_event(job,revision,attempt,stage)
                         VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (job, revision, attempt, stage),
            )

    return mark


def network_evidence(
    request: dict[str, Any],
    docs: dict[str, Any],
    prior: dict[str, Any] | None,
    payload: dict[str, Any] | None,
) -> tuple[bool | None, str]:
    corrected = (payload or {}).get("request", {}).get("network")
    if isinstance(corrected, bool):
        return corrected, "officer correction"
    saved = (prior or {}).get("policy_rules", {})
    if saved.get("network_source") == "officer correction":
        return saved["network"], "officer correction"
    if isinstance(request.get("network"), bool):
        return request["network"], "intake"
    # Only a verified structured hospital record can resolve an unknown.
    statuses = {
        p["hospital"]["network"]
        for p in docs.get("pages", [])
        if isinstance(p.get("hospital"), dict)
        and p["hospital"].get("verified") is True
        and isinstance(p["hospital"].get("network"), bool)
    }
    # Exact, high-confidence declarations only. Never infer from hospital names.
    for page in docs.get("pages", []):
        if page.get("kind") not in ("bill", "discharge"):
            continue
        for line in page.get("lines", []):
            match = re.fullmatch(
                r"\s*(?:hospital network(?: status)?|network hospital)"
                r"\s*[:=]\s*(yes|no|network|non[- ]network)\s*",
                str(line.get("text", "")),
                re.I,
            )
            confidence = line.get("confidence")
            if match and isinstance(confidence, (int, float)) and confidence >= 90:
                statuses.add(match[1].casefold() in {"yes", "network"})
    if len(statuses) == 1:
        return statuses.pop(), "hospital declaration"
    return None, "unknown"


def assess(
    client: httpx.Client,
    job: UUID,
    request: dict[str, Any],
    last: bool,
    *,
    mark: Callable[[str], None] = lambda _: None,
    prior: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    started = time.monotonic()
    mark(
        "verified evidence"
        if payload and payload["request"]["scope"] == "adjudication"
        else "OCR and extraction"
    )
    if prior and payload:
        raw = prior["documents"]
        if payload["request"]["scope"] in ("full", "evidence"):
            manifest = {"batches": payload.get("batches", [])}
            if payload.get("retired"):
                manifest["retired"] = payload["retired"]
            token = payload["request"]["token"]
            suffix = f"?fresh={token}" if payload["request"]["scope"] == "full" else ""
            raw = call(client, "DOCUMENT", f"/internal/extract/{job}{suffix}", manifest)
            expected = {p["ordinal"] for p in prior["documents"]["pages"]}
            expected.update((payload.get("receipt") or {}).get("ordinals", []))
            expected.difference_update(payload.get("retired", []))
            if expected != {p["ordinal"] for p in raw["pages"]}:
                raise ValueError("Evidence manifest mismatch")
            if not suffix:
                previous = {
                    (p["ordinal"], p["page"]): p for p in prior["documents"]["pages"]
                }
                if any(
                    previous.get((p["ordinal"], p["page"]), p) != p
                    for p in raw["pages"]
                ):
                    raise ValueError(
                        "Previous extraction changed. Re-extract all documents."
                    )
        docs = deepcopy(raw)
        docs["officer_refresh"] = True
        receipt = payload.get("receipt")
        replacing = bool(receipt and receipt.get("replaces") is not None)
        if replacing and receipt:
            incoming = [p for p in raw["pages"] if p["ordinal"] in receipt["ordinals"]]
            if not any(p["kind"] == "bill" for p in incoming):
                raise ValueError("Replacement invoice not recognized")
        if receipt and receipt["category"] in ("revised bill", "replacement withdrawn"):
            docs.setdefault("issues", []).append("verify_replacement")
        if "verify_replacement" in prior["documents"].get(
            "issues", []
        ) or "verify_replacement" in prior.get("reasons", []):
            docs.setdefault("issues", []).append("verify_replacement")
        docs["prior_flags"] = prior["result"]["fraud_flags"]
        docs["confirmed_fields"] = [edit["field"] for edit in payload["edits"].values()]
        docs["issues"] = sorted(
            set(docs.get("issues", []))
            | {
                i
                for i in prior["documents"].get("issues", [])
                if i.startswith(
                    ("cross_claim", "repeated_bill", "verify_invoice", "verify_bill")
                )
            }
        )
        for edit in payload["edits"].values():
            f = locate(docs, edit)
            if f["value"] != edit["original"]:
                raise ValueError("Source changed")
            f["value"] = edit["value"]
            f["confirmed"] = True
            if edit["field"] == "total_billed":
                docs["issues"].append("verify_ocr_amount")
        if {"admission_date", "discharge_date"} & set(docs["confirmed_fields"]):
            # Recompute only date conflicts from the overlaid fields. The
            # adjudicator still checks chronology and birth date independently.
            dates = {
                key: {
                    str(f["value"])
                    for p in docs["pages"]
                    for f in p["fields"]
                    if f["field"] == key and f["value"]
                }
                for key in ("admission_date", "discharge_date")
            }
            resolved = {
                "conflict_" + key
                for key, values in dates.items()
                if len(values) == 1 and key in docs["confirmed_fields"]
            }
            if all(len(values) == 1 for values in dates.values()) and (
                min(dates["admission_date"]) <= min(dates["discharge_date"])
            ):
                resolved.add("check_dates")
            docs["issues"] = sorted(set(docs["issues"]) - resolved)
    else:
        raw = docs = call(client, "DOCUMENT", f"/internal/extract/{job}", {})
    mark("Policy lookup")
    lookup_issue = "unavailable"
    extracted = time.monotonic()
    try:
        policy = call(
            client,
            "INTEGRATION",
            "/internal/lookup",
            {"policy_number": request["policy_number"]},
        )
        if policy.get("PolicyNumber") != request["policy_number"]:
            raise ValueError("Unexpected policy")
    except (httpx.HTTPError, ValueError) as exc:
        logging.getLogger(__name__).warning(
            "policy_lookup_failed category=%s http=%d fallback=%s",
            type(exc).__name__,
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else 0,
            last,
        )
        if not last:
            raise
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
            try:
                if exc.response.json() == {"detail": "POLICY_NOT_FOUND"}:
                    lookup_issue = "not_found"
            except ValueError:
                pass
        policy = {}
    looked_up = time.monotonic()
    replay: dict[str, Any] = {}
    if prior:
        refs = prior.get("citations", [])
        saved = prior.get("terms_snapshot")
        if (
            not refs
            and not saved
            and not prior.get("lookup_issue")
            and ("policy_unavailable" not in prior.get("reasons", []))
        ):
            raise ValueError("Historical policy unavailable")
        if refs or saved:
            if any(
                not all(
                    ref.get(k) for k in ("plan", "version", "quote", "clause", "source")
                )
                for ref in refs
            ):
                raise ValueError("Historical policy unavailable")
            replay = {"historical_refs": refs, "terms_snapshot": saved}
    network, source = network_evidence(request, docs, prior, payload)
    mark("Financial assessment and fraud verification")
    output = call(
        client,
        "ADJUDICATION",
        "/internal/assess",
        {
            "documents": docs,
            "policy": policy,
            "network": network,
            "network_source": source,
            **replay,
        },
    )
    if not policy:
        output["lookup_issue"] = lookup_issue
    output["stage_ms"] = {
        "documents": round((extracted - started) * 1000),
        "lookup": round((looked_up - extracted) * 1000),
        "adjudication": round((time.monotonic() - looked_up) * 1000),
    }
    mark("Validate recommendation")
    result = Result.model_validate(output["result"])
    if not policy and result.decision != "query":
        raise ValueError("No policy for decision")
    output["result"] = result.model_dump()
    output["documents"] = raw
    if payload:
        if prior:
            versions = {
                (r["plan"], r["version"])
                for r in prior.get("citations", [])
                if r.get("version") and r.get("plan")
            }
            current = {
                (r["plan"], r["version"])
                for r in output.get("citations", [])
                if r.get("version") and r.get("plan")
            }
            if versions and current and versions != current:
                raise ValueError("Policy version changed")
        if "policy_unavailable" in output.get("reasons", []):
            raise ValueError("Policy unavailable")
        output["confirmed"] = list(payload["edits"].values())
        output["provenance"] = {
            "rules": output.get("workflow", {}).get("version"),
            "extraction": raw.get("revision"),
            "policy": [
                {k: ref[k] for k in ("plan", "version", "model") if k in ref}
                for ref in output.get("citations", [])
            ],
            "scope": payload["request"]["scope"],
        }
    return output


def step(client: httpx.Client) -> bool:
    # Fence stale workers with the attempt number, without locking during HTTP.
    with psycopg.connect() as db:
        row = db.execute("""UPDATE app.eval_intake
            SET attempts=attempts+1,
            processing_started=coalesce(processing_started,clock_timestamp()),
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
        output = assess(
            client, job, request, attempt >= 3, mark=recorder(job, 0, attempt)
        )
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


def replay_failure(exc: Exception) -> tuple[str, bool]:
    """Return a safe reason and whether repeating this request can help."""
    if isinstance(exc, ValueError) and str(exc) in {
        "Source changed",
        "Evidence changed",
        "Policy unavailable",
        "Policy version changed",
        "Historical policy unavailable",
        "Replacement invoice not recognized",
        "Evidence manifest mismatch",
        "Previous extraction changed. Re-extract all documents.",
    }:
        return str(exc), str(exc) == "Policy unavailable"
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        if response.request.url.path == "/internal/assess":
            if response.status_code == 409:
                try:
                    body = response.json()
                except ValueError:
                    body = None
                reason = body.get("detail") if isinstance(body, dict) else None
                if isinstance(reason, str) and reason in {
                    "Invalid historical snapshot",
                    "Historical plan mismatch",
                    "Historical citation mismatch",
                    "Policy version changed",
                    "Historical policy unavailable",
                }:
                    return reason, False
                return "Assessment request conflict", True
            if response.status_code == 422:
                return "Assessment input rejected", False
    if isinstance(exc, httpx.HTTPError):
        return "Service request failed. Verify availability and retry.", True
    return "Evidence validation failed. Inspect sources and retry.", True


def refresh_step(client: httpx.Client) -> bool:
    with psycopg.connect() as db:
        row = db.execute("""UPDATE app.reassessment r
          SET attempts=attempts+1,state='processing',
                started=coalesce(started,clock_timestamp()),
          lease_until=now()+interval '15 minutes'
          WHERE (job,revision)=(SELECT job,revision FROM app.reassessment
          WHERE state IN ('queued','processing') AND coalesce(lease_until,now())<=now()
          ORDER BY requested LIMIT 1 FOR UPDATE SKIP LOCKED)
          RETURNING job,revision,attempts,payload,prior,
          (SELECT request FROM app.eval_intake e WHERE e.job=r.job)""").fetchone()
    if not row:
        return False
    job, revision, attempt, payload, prior, request = row
    detail: dict[str, Any] = {"revision": revision, "attempt": attempt}
    output = None
    try:
        output = assess(
            client,
            job,
            request,
            False,
            prior=prior,
            payload=payload,
            mark=recorder(job, revision, attempt),
        )
        state = "ready"
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError) as exc:
        detail["failure"], retryable = replay_failure(exc)
        detail["error"] = type(exc).__name__
        state = "processing" if retryable and attempt < 3 else "failed"
    with psycopg.connect() as db:
        changed = db.execute(
            """UPDATE app.reassessment SET state=%s,
           lease_until=now()+interval '4 seconds',finished=CASE WHEN %s THEN now() END
           WHERE job=%s AND revision=%s AND attempts=%s AND state='processing'""",
            (state, state != "processing", job, revision, attempt),
        )
        if changed.rowcount:
            if output:
                db.execute(
                    """UPDATE app.eval_intake SET assessment=%s
                   WHERE job=%s AND source IN ('manual','sample')""",
                    (Jsonb(output), job),
                )
            db.execute(
                """INSERT INTO app.claim_audit(job,actor,event,detail)
              VALUES (%s,'assessment-worker',%s,%s)""",
                (job, "refresh_" + state, Jsonb(detail)),
            )
    return True


def run() -> None:
    with httpx.Client(timeout=httpx.Timeout(480, connect=5), trust_env=False) as client:
        while True:
            try:
                if not step(client) and not refresh_step(client):
                    time.sleep(1)
            except psycopg.Error as exc:
                print("Database unavailable", type(exc).__name__, flush=True)
                time.sleep(4)


if __name__ == "__main__":
    run()
