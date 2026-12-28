CREATE TABLE review_credentials (
    token_digest bytea PRIMARY KEY,
    actor text NOT NULL CHECK (btrim(actor) <> ''),
    project_scope text NOT NULL,
    role text NOT NULL CHECK (role IN ('viewer', 'approver')),
    expires_at timestamptz NOT NULL,
    UNIQUE (actor, project_scope)
);

-- Each final decision is itself the audit event. No mutable status copy.
CREATE TABLE review_events (
    run_id uuid NOT NULL REFERENCES workflow_runs,
    issue_key text NOT NULL,
    current_owner text,
    proposed_owner text NOT NULL,
    actor text NOT NULL,
    project_scope text NOT NULL,
    decision text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 500),
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, issue_key)
);

CREATE FUNCTION prevent_review_edits() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Review events are append-only';
END;
$$;

CREATE TRIGGER immutable_reviews BEFORE UPDATE OR DELETE ON review_events
    FOR EACH ROW EXECUTE FUNCTION prevent_review_edits();
