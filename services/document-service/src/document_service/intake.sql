CREATE TABLE IF NOT EXISTS app.eval_document (
    job uuid NOT NULL,
    ordinal integer NOT NULL,
    sha256 text NOT NULL,
    kind text NOT NULL,
    pages integer NOT NULL,
    content bytea NOT NULL,
    PRIMARY KEY (job, ordinal)
);
