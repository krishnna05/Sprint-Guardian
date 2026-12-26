CREATE TABLE organizations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (btrim(name) <> '')
);

CREATE TABLE projects (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id uuid NOT NULL REFERENCES organizations,
    project_key text NOT NULL CHECK (btrim(project_key) <> ''),
    UNIQUE (organization_id, project_key)
);

CREATE TABLE sprints (
    project_id uuid NOT NULL REFERENCES projects,
    board_id bigint NOT NULL,
    sprint_id bigint NOT NULL,
    name text NOT NULL,
    starts_at timestamptz,
    ends_at timestamptz,
    PRIMARY KEY (project_id, board_id, sprint_id),
    CHECK (ends_at > starts_at)
);

CREATE TABLE team_members (
    project_id uuid NOT NULL REFERENCES projects,
    account_id text NOT NULL,
    display_name text NOT NULL,
    skills text[] NOT NULL DEFAULT '{}',
    wip_limit integer CHECK (wip_limit >= 0),
    capacity_points numeric CHECK (capacity_points >= 0),
    assignment_allowed boolean NOT NULL DEFAULT false,
    PRIMARY KEY (project_id, account_id)
);

CREATE TABLE issues (
    project_id uuid NOT NULL REFERENCES projects,
    issue_key text NOT NULL,
    summary text NOT NULL,
    status text NOT NULL,
    assignee_id text,
    story_points numeric CHECK (story_points >= 0),
    updated_at timestamptz NOT NULL,
    custom_fields jsonb NOT NULL DEFAULT '{}',
    PRIMARY KEY (project_id, issue_key)
);

CREATE INDEX issues_sync ON issues (project_id, updated_at, issue_key);

CREATE TABLE sprint_issues (
    project_id uuid NOT NULL,
    board_id bigint NOT NULL,
    sprint_id bigint NOT NULL,
    issue_key text NOT NULL,
    PRIMARY KEY (project_id, board_id, sprint_id, issue_key),
    FOREIGN KEY (project_id, board_id, sprint_id) REFERENCES sprints,
    FOREIGN KEY (project_id, issue_key) REFERENCES issues
);

CREATE TABLE sprint_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL,
    board_id bigint NOT NULL,
    sprint_id bigint NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT now(),
    metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
    FOREIGN KEY (project_id, board_id, sprint_id) REFERENCES sprints
);

CREATE INDEX latest_snapshot ON sprint_snapshots
    (project_id, board_id, sprint_id, captured_at DESC);
