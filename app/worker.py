"""Run with python -m app.worker. Each replica owns one database connection."""

import asyncio
import logging
import os

import psycopg

from app.core.orchestrator import process_one


async def main() -> None:
    while True:
        try:
            async with await psycopg.AsyncConnection.connect(
                os.environ["DATABASE_URL"], connect_timeout=5, autocommit=True,
                options="-c idle_in_transaction_session_timeout=60000",
            ) as db:
                while True:
                    if not await process_one(db):
                        await asyncio.sleep(1)
        except psycopg.OperationalError:
            logging.exception("Worker connection lost, reconnecting")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
