CREATE TABLE workflow_runs (
    id uuid PRIMARY KEY,
    workflow text NOT NULL CHECK (workflow = 'demo_sprint_v1'),
    snapshot jsonb NOT NULL,
    next_step text CHECK (next_step IN ('health', 'balance')),
    status text NOT NULL CHECK (status IN ('pending', 'failed', 'completed')),
    results jsonb NOT NULL DEFAULT '{}',
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'completed') = (next_step IS NULL)),
    CHECK ((results ? 'health') = (next_step IS DISTINCT FROM 'health')),
    CHECK ((results ? 'balance') = (status = 'completed'))
);
