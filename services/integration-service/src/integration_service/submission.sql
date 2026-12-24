-- Apply to claimiq_integration as integration_migrator, never as the runtime user.
CREATE TABLE IF NOT EXISTS app.starr_submission (
    claim_id text PRIMARY KEY,
    request_id uuid UNIQUE NOT NULL,
    payload_hash text NOT NULL,
    officer text NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    reference text,
    remote_status text,
    created_at timestamptz NOT NULL DEFAULT now(),
    checked_at timestamptz
);

-- Existing rows without a stored amount must be checked by the original officer.
ALTER TABLE app.starr_submission
 ADD COLUMN IF NOT EXISTS expected_amount numeric(16,2),
 ADD COLUMN IF NOT EXISTS expected_decision text,
 ADD COLUMN IF NOT EXISTS due_at timestamptz,
 ADD COLUMN IF NOT EXISTS checks integer NOT NULL DEFAULT 0,
 ADD COLUMN IF NOT EXISTS last_issue text;
CREATE INDEX IF NOT EXISTS starr_due ON app.starr_submission(due_at)
 WHERE due_at IS NOT NULL AND remote_status IS NULL;
CREATE TABLE IF NOT EXISTS app.starr_checks (
 request_id uuid NOT NULL REFERENCES app.starr_submission(request_id) ON DELETE CASCADE,
 checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 outcome text NOT NULL,
 actor text NOT NULL
);
CREATE INDEX IF NOT EXISTS starr_history ON app.starr_checks(request_id,checked_at DESC);
