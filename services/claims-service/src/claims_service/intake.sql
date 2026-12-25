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
