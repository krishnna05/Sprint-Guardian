"""Shared workflow metrics from PostgreSQL and per-process HTTP metrics."""

from fastapi import APIRouter, HTTPException, Request, Response
from prometheus_client import CollectorRegistry, Gauge, generate_latest
from psycopg import Error
from psycopg.rows import dict_row

from app.reviewer import OPERATIONS
from app.reviews import Bearer, authorize
from app.telemetry import registry

router = APIRouter(tags=["Operations"])
WORKER_TIMEOUT = 30


async def snapshot(db):
    async with db.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT now() AS sampled_at,
                count(*) FILTER (WHERE status = 'failed') AS failed_runs,
                count(*) FILTER (WHERE next_attempt_at <= now()) AS due,
                count(*) FILTER (WHERE next_attempt_at > now()) AS delayed,
                greatest(0, extract(epoch FROM now() - min(next_attempt_at)))::int AS oldest_seconds,
                (SELECT extract(epoch FROM now() - last_seen)::int
                 FROM worker_heartbeat WHERE service = 'queue') AS heartbeat_seconds
            FROM workflow_runs
        """)
        data = await cursor.fetchone()
        age = data["heartbeat_seconds"]
        data["worker_up"] = age is not None and age < WORKER_TIMEOUT
        await cursor.execute("""
            SELECT step, count(*) AS attempts,
                count(*) FILTER (WHERE outcome = 'success') AS successes,
                count(*) FILTER (WHERE outcome = 'retry') AS retries,
                count(*) FILTER (WHERE outcome = 'failed') AS failures,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
            FROM workflow_attempts WHERE finished_at >= now() - interval '24 hours'
            GROUP BY step ORDER BY step
        """)
        data["steps"] = await cursor.fetchall()
        return data


async def report(request: Request, credentials: Bearer):
    try:
        async with request.app.state.pool.connection() as db:
            await authorize(db, credentials.credentials, write=False, required_scope=OPERATIONS)
            return await snapshot(db)
    except Error as exc:
        raise HTTPException(
            503, "Monitoring database unavailable", headers={"Retry-After": "3"}
        ) from exc


@router.get("/operations/summary")
async def summary(request: Request, response: Response, credentials: Bearer):
    response.headers["Cache-Control"] = "no-store"
    return await report(request, credentials)


def export(data):
    shared = CollectorRegistry()
    for field, description in {
        "worker_up": "At least one queue worker reported within 30 seconds.",
        "due": "Scheduled steps due, including in-flight work.",
        "delayed": "Steps awaiting a scheduled retry.",
        "oldest_seconds": "Age of oldest due step in seconds.",
        "failed_runs": "Runs currently in failed state.",
    }.items():
        Gauge("guardian_" + field, description, registry=shared).set(data[field])
    counts = Gauge(
        "guardian_step_attempts_24h",
        "Step outcomes in the last 24 hours.",
        ["step", "outcome"],
        registry=shared,
    )
    p95 = Gauge("guardian_step_p95_seconds", "Step p95 over 24 hours.", ["step"], registry=shared)
    for row in data["steps"]:
        for outcome in ("successes", "retries", "failures"):
            counts.labels(row["step"], outcome).set(row[outcome])
        p95.labels(row["step"]).set(row["p95_ms"] / 1000)
    return generate_latest(shared) + generate_latest(registry)


@router.get("/metrics", response_class=Response)
async def metrics(request: Request, credentials: Bearer):
    return Response(
        export(await report(request, credentials)), media_type="text/plain; version=0.0.4"
    )
