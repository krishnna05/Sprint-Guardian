from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import Error, OperationalError
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.database import lifespan
from app.demo import router as demo_router
from app.guardrails import Guardrails
from app.jira_dashboard import router as jira_router
from app.operations import router as operations_router
from app.telemetry import RequestMetrics, event
from app.reviews import router as review_router
from app.workflows import router as workflow_router

app = FastAPI(title="Sprint Guardian", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"],
                   www_redirect=False)
app.add_middleware(Guardrails)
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
    return FileResponse(dashboard / "index.html")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "Invalid request parameters"}, status_code=422)


@app.exception_handler(OperationalError)
@app.exception_handler(PoolTimeout)
@app.exception_handler(TooManyRequests)
async def unavailable(request, exc):
    event("database_unavailable", error=True, error_type=type(exc).__name__)
    return JSONResponse({"detail": "Database unavailable"}, status_code=503,
                        headers={"Retry-After": "3"})


@app.get("/health/live", tags=["Health"])
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["Health"])
async def ready(request: Request) -> dict[str, str]:
    try:
        async with request.app.state.pool.connection() as connection:
            await connection.execute("SELECT 1")
    except Error as exc:
        raise HTTPException(503, "Database unavailable", headers={"Retry-After": "3"}) from exc
    return {"status": "ready"}
