"""Read-only, ordinal-only benchmark audit. Run in the claims container."""

import json
import re
import sys


def code(value):
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value)
        else "unknown"
    )


def audit(rows, expected, model):
    failures = []
    if len(rows) != expected:
        failures.append("count_mismatch")
    applicable = verified = 0
    details = []
    revisions = {
        "workflow_revisions": set(),
        "ocr_revisions": set(),
        "policy_versions": set(),
        "models": set(),
    }
    for ordinal, (status, reasons, refs, workflow, ocr, trace, stages) in enumerate(
        rows, 1
    ):
        trace = trace or {}
        stages = {
            k: v
            for k, v in (stages or {}).items()
            if k in {"documents", "lookup", "adjudication"} and isinstance(v, int)
        }
        previous = 0
        for step in trace.get("steps") or []:
            elapsed = step.get("elapsed_ms")
            if isinstance(elapsed, int) and elapsed >= previous:
                stages["workflow_" + code(step.get("step"))] = elapsed - previous
                previous = elapsed
        refs = refs or []
        holds = [code(reason) for reason in reasons or []]
        if status != "ready":
            failures.append("not_ready")
        if "policy_unavailable" in holds:
            failures.append("policy_unavailable")
        for key, value in (("workflow_revisions", workflow), ("ocr_revisions", ocr)):
            if value:
                revisions[key].add(value)
        for ref in refs:
            for field, key in (("model", "models"), ("version", "policy_versions")):
                if ref.get(field):
                    revisions[key].add(ref[field])
        candidates = [r for r in refs if r.get("clause") != "7.4"]
        missing = []
        if candidates:
            applicable += 1
            missing = [
                {
                    "clause": r.get("clause"),
                    "components": [
                        key
                        for key in ("quote", "model", "explanation")
                        if not isinstance(r.get(key), str) or not r[key].strip()
                    ],
                }
                for r in candidates
            ]
            if any(not ref["components"] for ref in missing):
                verified += 1
                missing = []
            elif model:
                failures.append("missing_attributed_explanation")
        clause = str(trace.get("clause", ""))
        details.append(
            {
                "ordinal": ordinal,
                "status": code(status),
                "holds": holds,
                "reasoning": code(trace.get("state")),
                "clause": clause if re.fullmatch(r"\d+\.\d+", clause) else None,
                "error": code(trace.get("error")) if trace.get("error") else None,
                "missing": missing,
                "workflow": workflow,
                "ocr": ocr,
                "stage_ms": stages or {},
            }
        )
    if model and not applicable:
        failures.append("no_applicable_explanations")
    return {
        **{k: sorted(v) for k, v in revisions.items()},
        "applicable": applicable,
        "verified": verified,
        "failed_conditions": sorted(set(failures)),
        "claims": details,
    }


def main():
    import psycopg

    with psycopg.connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        rows = db.execute(
            """SELECT status, assessment->'reasons', assessment->'citations',
               assessment->'workflow'->>'version', assessment->'documents'->>'revision',
               jsonb_build_object('steps', assessment->'workflow'->'steps')
               || COALESCE(assessment->'reasoning', '{}'::jsonb), assessment->'stage_ms'
               FROM app.eval_intake WHERE source='eval' ORDER BY created_at, job"""
        ).fetchall()
    result = audit(rows, int(sys.argv[1]), sys.argv[2] == "model")
    print(json.dumps(result), flush=True)
    return int(bool(result["failed_conditions"]))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - suppress database and connection details
        print(
            json.dumps(
                {
                    "failed_conditions": ["audit_exception"],
                    "exception": type(exc).__name__,
                }
            )
        )
        sys.exit(1)
