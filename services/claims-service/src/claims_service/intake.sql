CREATE TABLE IF NOT EXISTS app.eval_intake (
    job uuid PRIMARY KEY,
    claim_id text UNIQUE NOT NULL,
    request jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','processing','failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    received_at timestamptz
);
CREATE TABLE IF NOT EXISTS app.eval_outbox (
    job uuid PRIMARY KEY REFERENCES app.eval_intake(job),
    sent_at timestamptz
);
CREATE INDEX IF NOT EXISTS eval_pending ON app.eval_outbox(job) WHERE sent_at IS NULL;

-- Run once under claims_migrator before enabling the assessment worker.
ALTER TABLE app.eval_intake
 ADD COLUMN IF NOT EXISTS assessment jsonb,
 ADD COLUMN IF NOT EXISTS ready_at timestamptz,
 ADD COLUMN IF NOT EXISTS lease_until timestamptz,
 ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'eval',
 ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;
ALTER TABLE app.eval_intake DROP CONSTRAINT IF EXISTS eval_intake_status_check;
ALTER TABLE app.eval_intake ADD CONSTRAINT eval_intake_status_check CHECK
 (status IN ('queued','processing','ready','failed') AND
 ((status='ready') = (assessment IS NOT NULL)));
CREATE INDEX IF NOT EXISTS pending_assessment ON app.eval_intake (received_at)
 WHERE status='processing' AND received_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS app.claim_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 job uuid NOT NULL REFERENCES app.eval_intake(job),
 actor text NOT NULL, event text NOT NULL,
 detail jsonb NOT NULL, at timestamptz NOT NULL DEFAULT now()
);
REVOKE UPDATE,DELETE ON app.claim_audit FROM claims_app;

CREATE TABLE IF NOT EXISTS app.officer_session (
    token_hash text PRIMARY KEY,
    officer text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS officer_session_expiry ON app.officer_session(expires_at);

-- Additive migration. Revision zero is snapshotted on the first request.
CREATE TABLE IF NOT EXISTS app.reassessment (
 job uuid NOT NULL REFERENCES app.eval_intake(job),
 revision integer NOT NULL CHECK (revision>0),
 previous integer NOT NULL CHECK (previous>=0 AND previous<revision),
 token uuid NOT NULL,
 actor text NOT NULL,
 payload jsonb NOT NULL,
 requested timestamptz NOT NULL DEFAULT now(),
 prior jsonb NOT NULL,
 state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','processing','ready','failed')),
 attempts integer NOT NULL DEFAULT 0,
 lease_until timestamptz,
 finished timestamptz,
 PRIMARY KEY(job,revision), UNIQUE(job,token)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_refresh ON app.reassessment(job)
 WHERE state IN ('queued','processing');
REVOKE UPDATE, DELETE ON app.reassessment FROM claims_app;
GRANT SELECT,INSERT,UPDATE(state,attempts,lease_until,finished) ON app.reassessment TO claims_app;

-- V006 operations
ALTER TABLE app.eval_intake
 ADD COLUMN IF NOT EXISTS assigned_to text,
 ADD COLUMN IF NOT EXISTS assigned_at timestamptz,
 ADD COLUMN IF NOT EXISTS ownership bigint NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS review_state text,
 ADD COLUMN IF NOT EXISTS processing_started timestamptz;
ALTER TABLE app.reassessment ADD COLUMN IF NOT EXISTS started timestamptz;
GRANT UPDATE(started) ON app.reassessment TO claims_app;
CREATE INDEX IF NOT EXISTS intake_owner ON app.eval_intake(assigned_to,reviewed_at);
CREATE INDEX IF NOT EXISTS audit_job ON app.claim_audit(job,id);

-- V007. Per-attempt events are insert-only. Revision zero denotes initial intake.
CREATE TABLE IF NOT EXISTS app.processing_event (
 job uuid NOT NULL REFERENCES app.eval_intake(job),
 revision integer NOT NULL CHECK (revision>=0),
 attempt integer NOT NULL CHECK (attempt>0),
 stage text NOT NULL,
 at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job,revision,attempt,stage)
);
GRANT SELECT,INSERT ON app.processing_event TO claims_app;
REVOKE UPDATE,DELETE ON app.processing_event FROM claims_app;
CREATE INDEX IF NOT EXISTS processing_latest ON app.processing_event
 (job,revision DESC,attempt DESC,at DESC);
