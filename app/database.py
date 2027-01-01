"""PostgreSQL connection lifecycle."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from psycopg_pool import AsyncConnectionPool


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = AsyncConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=0,
        max_size=5,
        max_waiting=20,
        timeout=3,
        open=False,
        kwargs={"connect_timeout": 3, "options": "-c statement_timeout=3000"},
    )
    async with pool:
        app.state.pool = pool
        yield
