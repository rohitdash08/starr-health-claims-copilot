"""Read-only summary. Pipe into the benchmark claims container."""

import sys
from collections import Counter

import psycopg

with psycopg.connect() as db:
    db.execute("SET TRANSACTION READ ONLY")
    rows = db.execute(
        """SELECT status,assessment->'reasons',assessment->'citations'
           FROM app.eval_intake WHERE source='eval'"""
    ).fetchall()

    details = db.execute(
        """SELECT claim_id, assessment->'result'->>'decision',
            assessment->'reasons', assessment->'ledger',
            assessment->'workflow'->>'outcome',
            assessment->'reasoning'->>'state'
           FROM app.eval_intake WHERE source='eval' ORDER BY claim_id"""
    ).fetchall()

# Synthetic benchmark only. Compare deduction types with offline gold labels.
for claim, decision, holds, ledger, outcome, reasoning in details:
    deductions = sorted({
        code for line in ledger or [] if line["payable"] < line["billed"]
        for code in line["clauses"]
    })
    print(claim, decision, "deduction clauses", deductions, "holds", holds,
          "review", outcome, "reasoning", reasoning)

reasons = Counter(code for _, codes, _ in rows for code in (codes or []))
print("Assessment reasons", dict(reasons))
print(
    "Claims with model explanation",
    sum(any(c.get("explanation") for c in refs or []) for _, _, refs in rows),
)
if (
    len(rows) != int(sys.argv[1])
    or reasons["policy_unavailable"]
    or any(r[0] != "ready" for r in rows)
):
    sys.exit("Incomplete or unavailable policy. Do not treat this run as validated.")

if sys.argv[2:] == ["model"]:
    applicable = [
        refs for _, _, refs in rows
        if any(ref.get("clause") != "7.4" for ref in refs or [])
    ]
    verified = sum(
        any(
            ref.get("model")
            and ref.get("quote")
            and str(ref.get("explanation") or "").strip()
            for ref in refs
        )
        for refs in applicable
    )
    print("Claims with attributed explanation / applicable", verified, len(applicable))
    if not applicable or verified != len(applicable):
        sys.exit("Missing clause explanations. Inspect policy service and latency.")
