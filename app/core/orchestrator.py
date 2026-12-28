"""Persist each read-only analysis and its transition in one transaction."""

import logging
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.core.allocation import Plan, plan_sprint
from app.core.health import SprintHealth, inspect_sprint
from app.integrations.jira import Issue
from app.integrations.mock_jira import demo_candidates

logger = logging.getLogger(__name__)


class Snapshot(BaseModel):
    sprint: list[Issue]
    history: list[Issue]
    as_of: datetime
    sprint_end: date


class Results(BaseModel):
    health: SprintHealth | None = None
    balance: Plan | None = None


class Run(BaseModel):
    id: UUID
    status: Literal["pending", "failed", "completed"]
    next_step: Literal["health", "balance"] | None
    attempts: int
    results: Results
    created_at: datetime
    updated_at: datetime


def execute_step(step: str, snapshot: Snapshot) -> Results:
    if step == "health":
        return Results(health=inspect_sprint(
            snapshot.sprint, as_of=snapshot.as_of, sprint_end=snapshot.sprint_end
        ))
    if step == "balance":
        return Results(balance=plan_sprint(
            snapshot.sprint, demo_candidates(None, snapshot.sprint, []),
            lambda issue: demo_candidates(issue, [], snapshot.history),
        ))
    raise ValueError("Unknown workflow step")


async def create_run(db: AsyncConnection, run_id: UUID, snapshot: Snapshot) -> None:
    async with db.transaction():
        await db.execute("""
            INSERT INTO workflow_runs (id, workflow, snapshot, next_step, status)
            VALUES (%s, 'demo_sprint_v1', %s, 'health', 'pending')
            ON CONFLICT (id) DO NOTHING
        """, (run_id, Jsonb(snapshot.model_dump(mode="json"))))


async def get_run(db: AsyncConnection, run_id: UUID) -> Run | None:
    async with db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, status, next_step, attempts, results, created_at, updated_at
            FROM workflow_runs WHERE id = %s AND workflow = 'demo_sprint_v1'
        """, (run_id,))
        row = await cursor.fetchone()
        return Run.model_validate(row) if row else None


async def advance(db: AsyncConnection, run_id: UUID) -> bool:
    """Serialize competing resumes. A disconnected worker releases the row lock."""
    async with db.transaction():
        cursor = await db.execute("""
            SELECT next_step, snapshot FROM workflow_runs
            WHERE id = %s AND workflow = 'demo_sprint_v1' AND status <> 'completed'
            FOR UPDATE
        """, (run_id,))
        row = await cursor.fetchone()
        if not row:
            return False
        step, data = row
        try:
            result = await run_in_threadpool(execute_step, step, Snapshot.model_validate(data))
            output = result.model_dump(mode="json", exclude_unset=True)
        except Exception:
            logger.exception("Workflow %s failed at %s", run_id, step)
            await db.execute("""
                UPDATE workflow_runs SET status = 'failed', attempts = attempts + 1,
                    updated_at = now() WHERE id = %s
            """, (run_id,))
            return False

        following = "balance" if step == "health" else None
        await db.execute("""
            UPDATE workflow_runs SET results = results || %s, next_step = %s,
                status = %s, attempts = attempts + 1, updated_at = now()
            WHERE id = %s
        """, (Jsonb(output), following, "pending" if following else "completed", run_id))
        return following is not None


async def resume(db: AsyncConnection, run_id: UUID) -> Run | None:
    while await advance(db, run_id):
        pass
    return await get_run(db, run_id)
