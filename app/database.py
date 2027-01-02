"""PostgreSQL connection lifecycle."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from psycopg_pool import AsyncConnectionPool

from app.settings import bounded, database_url


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = AsyncConnectionPool(
        database_url(),
        min_size=0,
        max_size=bounded("DB_POOL_SIZE", 5, 100),
        max_waiting=bounded("DB_MAX_WAITING", 20, 500),
        timeout=bounded("DB_POOL_TIMEOUT", 3, 60),
        open=False,
        kwargs={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
    )
    async with pool:
        app.state.pool = pool
        yield
