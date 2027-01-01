"""Database-backed demo routes, separate from the offline API."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request

from app.core.orchestrator import Run, Snapshot, create_run, get_run, resume
from app.demo import _snapshot, demo_reader
from app.integrations.mock_jira import AS_OF, SPRINT_END

router = APIRouter(prefix="/demo/runs", tags=["Sprint workflows"])


def require_run(run: Run | None) -> Run:
    if run is None:
        raise HTTPException(404, "Unknown sprint run")
    return run


def demo_snapshot() -> Snapshot:
    reader = demo_reader()
    return Snapshot(
        sprint=_snapshot(reader, "active"),
        history=_snapshot(reader, "closed"),
        as_of=AS_OF,
        sprint_end=SPRINT_END,
    )


@router.post("/queue", status_code=202)
async def enqueue(request: Request, run_id: UUID | None = None) -> Run:
    """Queue a new snapshot. Reusing a UUID returns its existing run unchanged."""
    run_id = run_id or uuid4()
    async with request.app.state.pool.connection() as db:
        await create_run(db, run_id, demo_snapshot(), queued=True)
        return require_run(await get_run(db, run_id))


@router.post("")
async def start(request: Request, run_id: UUID | None = None) -> Run:
    """Run both analyses. Supply a stable UUID to retry a lost request safely."""
    run_id = run_id or uuid4()
    async with request.app.state.pool.connection() as db:
        await create_run(db, run_id, demo_snapshot())
        return require_run(await resume(db, run_id))


@router.get("/{run_id}")
async def status(request: Request, run_id: UUID) -> Run:
    async with request.app.state.pool.connection() as db:
        return require_run(await get_run(db, run_id))


@router.post("/{run_id}/resume")
async def recover(request: Request, run_id: UUID) -> Run:
    """Continue from the first unfinished step using the original synthetic snapshot."""
    async with request.app.state.pool.connection() as db:
        return require_run(await resume(db, run_id))
