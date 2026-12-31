CREATE TABLE workflow_attempts (
    run_id uuid NOT NULL REFERENCES workflow_runs ON DELETE CASCADE,
    attempt integer NOT NULL,
    step text NOT NULL CHECK (step IN ('health', 'balance')),
    outcome text NOT NULL CHECK (outcome IN ('success', 'retry', 'failed')),
    duration_ms double precision NOT NULL CHECK (duration_ms >= 0),
    finished_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, attempt)
);

CREATE INDEX recent_attempts ON workflow_attempts (finished_at);

CREATE TABLE worker_heartbeat (
    service text PRIMARY KEY,
    last_seen timestamptz NOT NULL
);
