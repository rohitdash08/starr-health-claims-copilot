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
