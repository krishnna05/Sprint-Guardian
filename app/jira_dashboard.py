"""Read only the PostgreSQL project bound to the dashboard credential."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request, Response
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.reviewer import digest
from app.reviews import Bearer

router = APIRouter(tags=["Synced Jira"])


class ProjectIssue(BaseModel):
    issue_key: str
    summary: str
    status: str
    assigned: bool
    story_points: float | None
    updated_at: datetime


class ProjectView(BaseModel):
    project: str
    synced_through: datetime
    statuses: dict[str, int]
    unassigned: int
    matches: int
    issues: list[ProjectIssue]


async def read_project(
    db: AsyncConnection,
    token: str,
    search: str = "",
    status: str = "",
    offset: int = 0,
    limit: int = 20,
) -> ProjectView:
    cursor = await db.execute(
        """
        SELECT c.project_scope, p.id, p.project_key, s.synced_through
        FROM review_credentials c
        LEFT JOIN projects p ON c.project_scope = 'jira:' || p.id::text
        LEFT JOIN jira_sync_state s ON p.id = s.project_id
        WHERE c.token_digest = %s AND c.expires_at > now()
    """,
        (digest(token),),
    )
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(401, "Invalid or expired viewer token")
    _, project_id, key, synced = row
    if not project_id:
        raise HTTPException(403, "A Jira project viewer token is required")
    if not synced:
        raise HTTPException(409, "Waiting for the first completed sync")

    params = {
        "project": project_id,
        "search": search.strip(),
        "status": status,
        "offset": offset,
        "limit": limit,
    }
    cursor = await db.execute(
        """
        SELECT status, count(*), count(*) FILTER (WHERE assignee_id IS NULL),
               count(*) FILTER (WHERE (%(status)s = '' OR status = %(status)s)
                 AND strpos(lower(issue_key || ' ' || summary), lower(%(search)s)) > 0)
        FROM issues WHERE project_id = %(project)s GROUP BY status ORDER BY count(*) DESC, status
    """,
        params,
    )
    counts = await cursor.fetchall()
    async with db.cursor(row_factory=dict_row) as issues_cursor:
        await issues_cursor.execute(
            """
            SELECT issue_key, summary, status, assignee_id IS NOT NULL AS assigned,
                   story_points, updated_at
            FROM issues WHERE project_id = %(project)s
              AND (%(status)s = '' OR status = %(status)s)
              AND strpos(lower(issue_key || ' ' || summary), lower(%(search)s)) > 0
            ORDER BY updated_at DESC, issue_key DESC LIMIT %(limit)s OFFSET %(offset)s
        """,
            params,
        )
        return ProjectView(
            project=key,
            synced_through=synced,
            statuses={r[0]: r[1] for r in counts},
            unassigned=sum(r[2] for r in counts),
            matches=sum(r[3] for r in counts),
            issues=[ProjectIssue.model_validate(row) async for row in issues_cursor],
        )


@router.get("/jira/project")
async def project(
    request: Request,
    response: Response,
    credentials: Bearer,
    search: str = Query("", max_length=120),
    status: str = Query("", max_length=255),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> ProjectView:
    response.headers["Cache-Control"] = "no-store"
    async with request.app.state.pool.connection() as db, db.transaction():
        await db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return await read_project(db, credentials.credentials, search, status, offset, limit)
