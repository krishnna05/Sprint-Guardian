"""One-shot setup for the dedicated Compose database, including existing volumes."""

import psycopg
from psycopg import sql

from app.migrate import migrate
from app.settings import database_url, required

SERVICES = ("api", "worker", "sync", "reviewer")
LEGACY_TABLES = (
    "schema_migrations",
    "organizations",
    "projects",
    "sprints",
    "team_members",
    "issues",
    "sprint_issues",
    "sprint_snapshots",
    "workflow_runs",
    "review_credentials",
    "review_events",
    "jira_sync_state",
    "workflow_attempts",
    "worker_heartbeat",
)


def passwords() -> dict[str, str]:
    values = {service: required(f"{service.upper()}_DB_PASSWORD") for service in SERVICES}
    if len({required("PGPASSWORD"), *values.values()}) != len(values) + 1:
        raise ValueError("Database passwords must be distinct")
    return values


def ensure_role(db: psycopg.Connection, name: str, password: str | None) -> None:
    role = sql.Identifier(name)
    existing = db.execute(
        """
        SELECT shobj_description(oid, 'pg_authid'), rolsuper OR rolcreatedb OR rolcreaterole
               OR rolreplication OR rolbypassrls OR EXISTS
               (SELECT FROM pg_auth_members WHERE member = pg_roles.oid)
        FROM pg_roles WHERE rolname = %s
    """,
        (name,),
    ).fetchone()
    if existing is None:
        db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
        db.execute(sql.SQL("COMMENT ON ROLE {} IS 'Sprint Guardian managed'").format(role))
    elif existing != ("Sprint Guardian managed", False):
        raise RuntimeError(f"Refusing to reuse unmanaged or privileged role {name}")
    if password is not None:
        verifier = db.pgconn.encrypt_password(password.encode(), name.encode(), b"scram-sha-256")
        db.execute(
            sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(role, sql.Literal(verifier.decode()))
        )


def provision(db: psycopg.Connection) -> None:
    secrets = passwords()
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(73194102)")
        db.execute("SET LOCAL search_path TO public")
        ensure_role(db, "guardian_migrator", None)
        for service, password in secrets.items():
            ensure_role(db, f"guardian_{service}", password)
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("GRANT USAGE, CREATE ON SCHEMA public TO guardian_migrator")
        # Adopt only objects from the previous Compose installation.
        legacy = db.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public' AND tableowner = current_user
              AND tablename = ANY(%s)
        """,
            (list(LEGACY_TABLES),),
        ).fetchall()
        if legacy and ("schema_migrations",) not in legacy:
            raise RuntimeError("Found existing tables without a migration history")
        for (table,) in legacy:
            db.execute(
                sql.SQL("ALTER TABLE IF EXISTS public.{} OWNER TO guardian_migrator").format(
                    sql.Identifier(table)
                )
            )
        if ("review_events",) in legacy:
            db.execute("ALTER FUNCTION public.prevent_review_edits() OWNER TO guardian_migrator")
        if legacy and db.execute(
            "SELECT to_regprocedure('public.active_credential(bytea)') IS NOT NULL"
        ).fetchone() == (True,):
            db.execute("ALTER FUNCTION public.active_credential(bytea) OWNER TO guardian_migrator")
        db.execute("SET LOCAL ROLE guardian_migrator")
        migrate(db)
        db.execute("""
            GRANT USAGE ON SCHEMA public TO guardian_api, guardian_worker, guardian_sync, guardian_reviewer;
            GRANT SELECT, UPDATE (status, attempts, results, next_step, updated_at, next_attempt_at,
                consecutive_failures) ON workflow_runs TO guardian_api, guardian_worker;
            GRANT INSERT ON workflow_runs TO guardian_api;
            GRANT INSERT ON workflow_attempts TO guardian_api, guardian_worker;
            GRANT SELECT ON workflow_attempts, worker_heartbeat, projects, issues, jira_sync_state TO guardian_api;
            GRANT SELECT, INSERT ON review_events TO guardian_api;
            GRANT EXECUTE ON FUNCTION active_credential(bytea) TO guardian_api;
            GRANT SELECT, INSERT, UPDATE ON worker_heartbeat TO guardian_worker;
            GRANT SELECT, INSERT, UPDATE ON organizations, projects, issues, jira_sync_state TO guardian_sync;
            GRANT SELECT, INSERT, UPDATE, DELETE ON review_credentials TO guardian_reviewer;
            GRANT SELECT ON jira_sync_state TO guardian_reviewer;
        """)
        db.execute("RESET ROLE")


if __name__ == "__main__":
    with psycopg.connect(database_url()) as connection:
        provision(connection)
