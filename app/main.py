from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Error

from app.database import lifespan
from app.demo import router as demo_router
from app.jira_dashboard import router as jira_router
from app.operations import router as operations_router
from app.telemetry import RequestMetrics
from app.reviews import router as review_router
from app.workflows import router as workflow_router

app = FastAPI(title="Sprint Guardian", lifespan=lifespan)
app.add_middleware(RequestMetrics)
app.include_router(operations_router)
app.include_router(demo_router)
app.include_router(jira_router)
app.include_router(workflow_router)
app.include_router(review_router)

dashboard = Path(__file__).with_name("dashboard")
app.mount("/assets", StaticFiles(directory=dashboard), name="assets")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(dashboard / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
    })


@app.get("/health/live", tags=["Health"])
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["Health"])
async def ready(request: Request) -> dict[str, str]:
    try:
        async with request.app.state.pool.connection() as connection:
            await connection.execute("SELECT 1")
    except Error as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}
