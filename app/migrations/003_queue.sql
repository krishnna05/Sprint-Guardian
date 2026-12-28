ALTER TABLE workflow_runs
    ADD COLUMN next_attempt_at timestamptz,
    ADD COLUMN consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    ADD CONSTRAINT scheduled_only_when_pending
        CHECK (next_attempt_at IS NULL OR status = 'pending');

CREATE INDEX workflow_ready ON workflow_runs (next_attempt_at, id)
    WHERE next_attempt_at IS NOT NULL;
