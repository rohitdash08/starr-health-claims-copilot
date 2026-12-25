"""One-shot opt-in relabel for unreviewed demo samples only. No SOAP calls."""

import argparse
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from .coverage import eligible_in_full


def run(apply: bool) -> list[str]:
    ids = []
    with psycopg.connect(connect_timeout=5) as db:
        rows = db.execute("""SELECT job,claim_id,assessment FROM app.eval_intake
            WHERE source='sample' AND reviewed_at IS NULL AND status='ready'
            AND assessment->'result'->>'decision'='partial'
            ORDER BY job FOR UPDATE""").fetchall()
        for job, cid, a in rows:
            if not eligible_in_full(a):
                continue
            ids.append(cid)
            if apply:
                detail: dict[str, Any] = dict(
                    before=a["result"],
                    after={**a["result"], "decision": "approve"},
                    rule="eligible-v1.2",
                    reason="Only clause 5.1 exclusions",
                )
                db.execute(
                    """UPDATE app.eval_intake SET assessment=jsonb_set(
                    assessment,'{result}',%s) WHERE job=%s""",
                    (Jsonb(detail["after"]), job),
                )
                db.execute(
                    """INSERT INTO app.claim_audit(job,actor,event,detail)
                    VALUES (%s,'sample-maintenance','reclassify',%s)""",
                    (job, Jsonb(detail)),
                )
    return sorted(ids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    apply = parser.parse_args().apply
    print("Updated" if apply else "Preview", run(apply))
