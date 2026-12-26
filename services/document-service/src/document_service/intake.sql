CREATE TABLE IF NOT EXISTS app.eval_document (
    job uuid NOT NULL,
    ordinal integer NOT NULL,
    sha256 text NOT NULL,
    kind text NOT NULL,
    pages integer NOT NULL,
    content bytea NOT NULL,
    PRIMARY KEY (job, ordinal)
);

-- A committed page is a restart checkpoint. Retain old versions on parser upgrades.
CREATE TABLE IF NOT EXISTS app.eval_ocr (
    job uuid NOT NULL,
    ordinal integer NOT NULL,
    page integer NOT NULL CHECK (page > 0),
    revision text NOT NULL,
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job, ordinal, page, revision),
    FOREIGN KEY (job, ordinal) REFERENCES app.eval_document(job, ordinal)
);

CREATE TABLE IF NOT EXISTS app.eval_bill_key (
    method text NOT NULL,
    fingerprint text NOT NULL,
    job uuid NOT NULL,
    ordinal integer NOT NULL,
    page integer NOT NULL,
    revision text NOT NULL,
    PRIMARY KEY (method, fingerprint, job, ordinal, page, revision),
    FOREIGN KEY (job, ordinal, page, revision)
        REFERENCES app.eval_ocr(job, ordinal, page, revision)
);

-- Sample evidence must never generate duplicate flags on evaluator claims.
ALTER TABLE app.eval_document
    ADD COLUMN IF NOT EXISTS sample boolean NOT NULL DEFAULT false;

-- V006 operations
ALTER TABLE app.eval_document ADD COLUMN IF NOT EXISTS batch uuid;
CREATE UNIQUE INDEX IF NOT EXISTS supporting_hash ON app.eval_document(job,sha256)
 WHERE batch IS NOT NULL;
