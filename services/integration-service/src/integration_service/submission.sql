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
