ALTER TABLE organizations ADD COLUMN jira_cloud_id uuid UNIQUE;

CREATE TABLE jira_sync_state (
    project_id uuid PRIMARY KEY REFERENCES projects,
    synced_through timestamptz NOT NULL
);
