"""Run with docker compose run --rm --build sync [python -m app.sync --full]."""

import argparse
import math
import os
from uuid import UUID

import httpx
import psycopg
from psycopg.types.json import Jsonb

from app.integrations.jira_cloud import pages


def synchronize(db, client, cloud: UUID, project: str, points_field="", full=False) -> int:
    """Replay-safe page commits. Advance the watermark only after the final page."""
    with db.transaction():
        org = db.execute(
            """
            INSERT INTO organizations (name, jira_cloud_id) VALUES (%s, %s)
            ON CONFLICT (jira_cloud_id) DO UPDATE SET jira_cloud_id = excluded.jira_cloud_id
            RETURNING id
        """,
            (f"Jira {cloud}", cloud),
        ).fetchone()[0]
        project_id = db.execute(
            """
            INSERT INTO projects (organization_id, project_key) VALUES (%s, %s)
            ON CONFLICT (organization_id, project_key) DO UPDATE SET project_key = excluded.project_key
            RETURNING id
        """,
            (org, project),
        ).fetchone()[0]
        started, previous = db.execute(
            """
            SELECT now(), (SELECT synced_through FROM jira_sync_state WHERE project_id = %s)
        """,
            (project_id,),
        ).fetchone()

    minutes = None
    if previous and not full:
        minutes = max(0, math.ceil((started - previous).total_seconds() / 60)) + 5
    count = 0
    for batch in pages(client, cloud, project, minutes, points_field):
        with db.transaction(), db.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO issues (project_id, issue_key, summary, status, assignee_id,
                                    story_points, updated_at, custom_fields)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (project_id, issue_key) DO UPDATE SET
                    summary = excluded.summary, status = excluded.status,
                    assignee_id = excluded.assignee_id, story_points = excluded.story_points,
                    updated_at = excluded.updated_at, custom_fields = excluded.custom_fields
                WHERE issues.updated_at <= excluded.updated_at
            """,
                [
                    (
                        project_id,
                        t.key,
                        t.summary,
                        t.status,
                        t.owner,
                        t.points,
                        t.updated,
                        Jsonb(t.metadata),
                    )
                    for t in batch
                ],
            )
        count += len(batch)
    with db.transaction():
        db.execute(
            """
            INSERT INTO jira_sync_state VALUES (%s, %s)
            ON CONFLICT (project_id) DO UPDATE SET
                synced_through = greatest(jira_sync_state.synced_through, excluded.synced_through)
        """,
            (project_id, started),
        )
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    for key in ("JIRA_CLOUD_ID", "JIRA_PROJECT_KEY", "JIRA_EMAIL", "JIRA_API_TOKEN"):
        if not os.getenv(key):
            parser.error(f"Missing {key}")
    cloud = UUID(os.environ["JIRA_CLOUD_ID"])
    auth = (os.environ["JIRA_EMAIL"], os.environ["JIRA_API_TOKEN"])
    try:
        with httpx.Client(auth=auth, timeout=20, follow_redirects=False) as client:
            with psycopg.connect(os.environ["DATABASE_URL"]) as db:
                count = synchronize(
                    db,
                    client,
                    cloud,
                    os.environ["JIRA_PROJECT_KEY"],
                    os.getenv("JIRA_POINTS_FIELD", ""),
                    args.full,
                )
                project_row = db.execute(
                    """
                    SELECT p.id FROM projects p JOIN organizations o ON o.id = p.organization_id
                    WHERE o.jira_cloud_id = %s AND p.project_key = %s
                """,
                    (cloud, os.environ["JIRA_PROJECT_KEY"]),
                ).fetchone()
                if project_row is None:
                    raise RuntimeError("Synced project no longer exists")
                project_id = project_row[0]
    except httpx.HTTPStatusError as exc:
        raise SystemExit(
            f"Jira HTTP {exc.response.status_code}. Check access or retry later."
        ) from None
    print(f"Processed {count} Jira issues for project {project_id}")


if __name__ == "__main__":
    main()
