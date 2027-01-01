"""Apply ordered PostgreSQL migrations in one transaction."""

import os
from hashlib import sha256
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).with_name("migrations")


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS) -> None:
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise RuntimeError("Missing SQL migrations")

    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(73194102)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        applied: dict[str, str] = dict(
            conn.execute("SELECT filename, checksum FROM schema_migrations ORDER BY filename")
        )
        if list(applied) != [f.name for f in files[: len(applied)]]:
            raise RuntimeError("Migration history mismatch")

        for path in files:
            sql = path.read_text(encoding="utf-8")
            checksum = sha256(sql.encode()).hexdigest()
            if path.name in applied:
                if applied[path.name] != checksum:
                    raise RuntimeError(f"Modified migration: {path.name}")
                continue
            conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migrations (filename, checksum) VALUES (%s, %s)",
                (path.name, checksum),
            )


if __name__ == "__main__":
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        migrate(connection)
