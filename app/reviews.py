"""Human decisions on saved demo proposals. No Jira write capability."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from app.core.allocation import Move
from app.reviewer import SCOPE, digest

router = APIRouter(prefix="/demo/runs/{run_id}/reviews", tags=["Human review"])
Bearer = Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    current_owner: str | None
    proposed_owner: str
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=1, max_length=500)


class Event(Decision):
    run_id: UUID
    issue_key: str
    actor: str
    project_scope: str
    decided_at: datetime


class Review(BaseModel):
    pending: list[Move]
    history: list[Event]


async def authorize(
    db: AsyncConnection, token: str, *, write: bool, required_scope: str = SCOPE
) -> str:
    cursor = await db.execute(
        """
        SELECT actor, project_scope, role FROM review_credentials
        WHERE token_digest = %s AND expires_at > clock_timestamp() FOR SHARE
    """,
        (digest(token),),
    )
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(
            401, "Invalid or expired credential", headers={"WWW-Authenticate": "Bearer"}
        )
    actor, scope, role = row
    if scope != required_scope or role not in ({"approver"} if write else {"viewer", "approver"}):
        raise HTTPException(403, "Insufficient project permissions")
    return actor


async def proposals(db: AsyncConnection, run_id: UUID) -> dict[str, Move]:
    cursor = await db.execute(
        """
        SELECT status, results->'balance'->'moves' FROM workflow_runs
        WHERE id = %s AND workflow = 'demo_sprint_v1' FOR SHARE
    """,
        (run_id,),
    )
    row = await cursor.fetchone()
    if not row:
        raise HTTPException(404, "Unknown demo run")
    if row[0] != "completed":
        raise HTTPException(409, "Run has not completed")
    return {
        item["issue_key"]: Move(**item)
        for item in row[1]
        if item["decision"] == "pending_approval" and item["issue_key"].startswith("ENG-")
    }


async def record(
    db: AsyncConnection, token: str, run_id: UUID, issue_key: str, body: Decision
) -> Event:
    async with db.transaction():
        actor = await authorize(db, token, write=True)
        move = (await proposals(db, run_id)).get(issue_key)
        if not move:
            raise HTTPException(404, "No matching proposal")
        if (body.current_owner, body.proposed_owner) != (move.current_owner, move.proposed_owner):
            raise HTTPException(409, "Owner details differ from the saved proposal")
        async with db.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                """
                INSERT INTO review_events (run_id, issue_key, current_owner, proposed_owner,
                                           actor, project_scope, decision, reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id, issue_key) DO NOTHING RETURNING *
            """,
                (
                    run_id,
                    issue_key,
                    move.current_owner,
                    move.proposed_owner,
                    actor,
                    SCOPE,
                    body.decision,
                    body.reason,
                ),
            )
            event = await cursor.fetchone()
            if not event:
                raise HTTPException(409, "Already reviewed")
            return Event.model_validate(event)


@router.post("/{issue_key}", status_code=201)
async def decide(
    request: Request, run_id: UUID, issue_key: str, body: Decision, credentials: Bearer
) -> Event:
    """Record a final decision on one saved proposal. No assignment is executed."""
    async with request.app.state.pool.connection() as db:
        return await record(db, credentials.credentials, run_id, issue_key, body)


@router.get("")
async def inbox(request: Request, run_id: UUID, credentials: Bearer) -> Review:
    """Current review state. The original run remains an unchanged planning snapshot."""
    async with request.app.state.pool.connection() as db, db.transaction():
        await authorize(db, credentials.credentials, write=False)
        pending = await proposals(db, run_id)
        async with db.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                """
                SELECT * FROM review_events WHERE run_id = %s AND project_scope = %s
                ORDER BY decided_at, issue_key
            """,
                (run_id, SCOPE),
            )
            history = [Event.model_validate(row) async for row in cursor]
        for event in history:
            pending.pop(event.issue_key, None)
        return Review(pending=list(pending.values()), history=history)
