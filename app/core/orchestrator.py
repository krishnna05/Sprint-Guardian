"""Persist each read-only analysis and its transition in one transaction."""

from datetime import date, datetime
from time import perf_counter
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
from app.telemetry import event

MAX_FAILURES = 3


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
    next_attempt_at: datetime | None
    consecutive_failures: int
    results: Results
    created_at: datetime
    updated_at: datetime


def execute_step(step: str, snapshot: Snapshot) -> Results:
    if step == "health":
        return Results(
            health=inspect_sprint(
                snapshot.sprint, as_of=snapshot.as_of, sprint_end=snapshot.sprint_end
            )
        )
    if step == "balance":
        return Results(
            balance=plan_sprint(
                snapshot.sprint,
                demo_candidates(None, snapshot.sprint, []),
                lambda issue: demo_candidates(issue, [], snapshot.history),
            )
        )
    raise ValueError("Unknown workflow step")


async def create_run(
    db: AsyncConnection, run_id: UUID, snapshot: Snapshot, *, queued: bool = False
) -> None:
    async with db.transaction():
        await db.execute(
            """
            INSERT INTO workflow_runs (id, workflow, snapshot, next_step, status, next_attempt_at)
            VALUES (%s, 'demo_sprint_v1', %s, 'health', 'pending',
                    CASE WHEN %s THEN now() END)
            ON CONFLICT (id) DO NOTHING
        """,
            (run_id, Jsonb(snapshot.model_dump(mode="json")), queued),
        )


async def get_run(db: AsyncConnection, run_id: UUID) -> Run | None:
    async with db.transaction(), db.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            """
            SELECT id, status, next_step, attempts, results, created_at, updated_at,
                   next_attempt_at, consecutive_failures
            FROM workflow_runs WHERE id = %s AND workflow = 'demo_sprint_v1'
        """,
            (run_id,),
        )
        row = await cursor.fetchone()
        return Run.model_validate(row) if row else None


async def advance(db: AsyncConnection, run_id: UUID) -> bool:
    """Serialize competing resumes. A disconnected worker releases the row lock."""
    async with db.transaction():
        cursor = await db.execute(
            """
            SELECT next_step, snapshot FROM workflow_runs
            WHERE id = %s AND workflow = 'demo_sprint_v1' AND status <> 'completed'
              AND next_attempt_at IS NULL
            FOR UPDATE
        """,
            (run_id,),
        )
        row = await cursor.fetchone()
        if not row:
            return False
        return await _execute_locked(db, run_id, *row)


async def process_one(db: AsyncConnection) -> bool:
    """Claim one short, local step until commit. Disconnect rolls back the claim."""
    async with db.transaction():
        cursor = await db.execute("""
            SELECT id, next_step, snapshot, consecutive_failures FROM workflow_runs
            WHERE workflow = 'demo_sprint_v1' AND next_attempt_at <= now()
            ORDER BY next_attempt_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        row = await cursor.fetchone()
        if not row:
            return False
        await _execute_locked(db, *row)
        return True


async def _execute_locked(
    db: AsyncConnection, run_id: UUID, step: str, data: dict, failures: int | None = None
) -> bool:
    queued = failures is not None
    started = perf_counter()
    error_type = None
    try:
        result = await run_in_threadpool(execute_step, step, Snapshot.model_validate(data))
        output = result.model_dump(mode="json", exclude_unset=True)
    except Exception as exc:
        error_type = type(exc).__name__
        next_failure = (failures or 0) + 1
        retry = queued and next_failure < MAX_FAILURES
        delay = 2**next_failure if retry else None
        await db.execute(
            """
            UPDATE workflow_runs SET status = %s, attempts = attempts + 1,
                consecutive_failures = consecutive_failures + 1,
                next_attempt_at = clock_timestamp() + %s::integer * interval '1 second',
                updated_at = clock_timestamp() WHERE id = %s
        """,
            ("pending" if retry else "failed", delay, run_id),
        )
        outcome = "retry" if retry else "failed"
        following = None
    else:
        following = "balance" if step == "health" else None
        await db.execute(
            """
            UPDATE workflow_runs SET results = results || %s, next_step = %s,
                status = %s, attempts = attempts + 1, updated_at = clock_timestamp(),
                consecutive_failures = 0,
                next_attempt_at = CASE WHEN %s THEN clock_timestamp() END
            WHERE id = %s
        """,
            (
                Jsonb(output),
                following,
                "pending" if following else "completed",
                queued and following is not None,
                run_id,
            ),
        )
        outcome = "success"

    duration = round((perf_counter() - started) * 1000, 3)
    await db.execute(
        """
        INSERT INTO workflow_attempts (run_id, attempt, step, outcome, duration_ms)
        SELECT id, attempts, %s, %s, %s FROM workflow_runs WHERE id = %s
    """,
        (step, outcome, duration, run_id),
    )
    event(
        "workflow_step",
        run_id=str(run_id),
        step=step,
        outcome=outcome,
        executor="worker" if queued else "api",
        duration_ms=duration,
        error=error_type is not None,
        error_type=error_type,
    )
    return following is not None


async def resume(db: AsyncConnection, run_id: UUID) -> Run | None:
    while await advance(db, run_id):
        pass
    return await get_run(db, run_id)
