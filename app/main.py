from fastapi import FastAPI, HTTPException, Request
from psycopg import Error

from app.database import lifespan
from app.demo import router as demo_router
from app.reviews import router as review_router
from app.workflows import router as workflow_router

app = FastAPI(title="Sprint Guardian", lifespan=lifespan)
app.include_router(demo_router)
app.include_router(workflow_router)
app.include_router(review_router)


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
