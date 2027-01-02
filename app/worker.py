"""Run with python -m app.worker. Each replica owns one database connection."""

import asyncio
from time import monotonic

import psycopg

from app.core.orchestrator import process_one
from app.settings import database_url
from app.telemetry import event


async def main() -> None:
    while True:
        try:
            async with await psycopg.AsyncConnection.connect(
                database_url(),
                connect_timeout=5,
                autocommit=True,
                options="-c idle_in_transaction_session_timeout=60000",
            ) as db:
                heartbeat = 0.0
                event("worker_connected")
                while True:
                    if monotonic() >= heartbeat:
                        await db.execute("""
                            INSERT INTO worker_heartbeat VALUES ('queue', now())
                            ON CONFLICT (service) DO UPDATE SET last_seen = now()
                        """)
                        heartbeat = monotonic() + 10
                    if not await process_one(db):
                        await asyncio.sleep(1)
        except psycopg.OperationalError:
            event("worker_reconnecting", error=True)
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
