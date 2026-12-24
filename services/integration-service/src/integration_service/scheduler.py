"""UTC cron worker. Only reconcile known references. Never initiate a decision."""

import argparse
import logging
import os
import signal
import threading
from datetime import UTC, datetime
from typing import Any

import psycopg
from croniter import croniter
from psycopg.rows import dict_row

from .soap import Core, CoreError

MAX_CHECKS = 6
LOG = logging.getLogger(__name__)


def record(
    db: psycopg.Connection[Any], claim: str, actor: str, status: str | None
) -> None:
    # One atomic write for the audit event and the next scheduled check.
    db.execute(
        """WITH changed AS (
      UPDATE app.starr_submission SET checked_at=now(), remote_status=%s,
      checks=checks+1, last_issue=CASE WHEN %s::text IS NULL THEN 'unresolved' END,
      due_at=CASE WHEN %s::text IS NULL AND checks+1 < %s THEN
        now()+make_interval(mins => (1 << least(checks,5))) END
      WHERE claim_id=%s AND remote_status IS NULL RETURNING request_id
    ) INSERT INTO app.starr_checks(request_id,actor,outcome)
      SELECT request_id,%s,%s FROM changed""",
        (
            status,
            status,
            status,
            MAX_CHECKS,
            claim,
            actor,
            "matched" if status else "unresolved",
        ),
    )


def run_due(core: Core, stop: threading.Event | None = None) -> int:
    if os.getenv("STARR_ENABLE_SUBMIT") != "true":
        return 0
    done = 0
    with psycopg.connect(autocommit=True, connect_timeout=5) as db:
        jobs = db.execute("""SELECT claim_id FROM app.starr_submission
         WHERE due_at<=now() AND remote_status IS NULL AND reference IS NOT NULL
         AND expected_amount IS NOT NULL AND expected_decision IS NOT NULL
         ORDER BY due_at LIMIT 20""").fetchall()
        for (claim,) in jobs:
            if stop and stop.is_set():
                break
            locked = db.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (claim,)
            ).fetchone()
            if not locked or not locked[0]:
                continue
            try:
                row = db.execute(
                    """SELECT expected_amount,expected_decision,reference
                 FROM app.starr_submission WHERE claim_id=%s AND due_at<=now()
                 AND remote_status IS NULL AND checks<%s""",
                    (claim, MAX_CHECKS),
                ).fetchone()
                if not row:
                    continue
                fields = {
                    "ClaimId": claim,
                    "PayableAmount": str(row[0]),
                    "Decision": row[1],
                }
                try:
                    status = core.reconcile(fields, row[2])["Status"]
                except CoreError:
                    status = None
                record(db, claim, "scheduler", status)
                done += 1
            finally:
                db.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s,0))", (claim,)
                )
    return done


def snapshot(claim: str) -> dict[str, Any]:
    with psycopg.connect(row_factory=dict_row, connect_timeout=3) as db:
        row = db.execute(
            """SELECT request_id,reference,remote_status,attempts,checks,
            checked_at,due_at, CASE
            WHEN remote_status IS NOT NULL THEN 'matched'
            WHEN reference IS NULL AND attempts>0 THEN 'unconfirmed'
            WHEN reference IS NULL THEN 'not_sent'
            WHEN due_at IS NULL THEN 'attention'
            ELSE 'pending' END AS state
            FROM app.starr_submission WHERE claim_id=%s""",
            (claim,),
        ).fetchone()
        if not row:
            return {"state": "not_sent"}
        row["history"] = db.execute(
            """SELECT checked_at,actor,outcome FROM app.starr_checks
             WHERE request_id=%s ORDER BY checked_at DESC LIMIT 10""",
            (row.pop("request_id"),),
        ).fetchall()
        return row


def next_tick(spec: str, now: datetime) -> datetime:
    if len(spec.split()) != 5:
        raise ValueError("Expected a five-field UTC cron expression")
    return croniter(spec, now).get_next(datetime)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    once = parser.parse_args().once
    logging.basicConfig(level=logging.INFO)
    spec = os.getenv("STARR_RECONCILE_CRON", "* * * * *")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    core = Core()
    LOG.info("Reconciler enabled=%s", os.getenv("STARR_ENABLE_SUBMIT") == "true")
    while not stop.is_set():
        now = datetime.now(UTC)
        if not once and stop.wait((next_tick(spec, now) - now).total_seconds()):
            break
        try:
            count = run_due(core, stop)
            if count or once:
                LOG.info("Status checks completed=%d", count)
        except psycopg.Error:
            LOG.error("Reconciliation storage unavailable")
            if once:
                raise SystemExit(1) from None
        if once:
            break


if __name__ == "__main__":
    main()
