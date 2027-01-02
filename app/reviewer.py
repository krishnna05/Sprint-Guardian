"""Local administrator CLI. Issuing a new credential replaces the previous one."""

import argparse
import hashlib
import secrets
from uuid import UUID

import psycopg

from app.settings import database_url

SCOPE = "demo:ENG"
OPERATIONS = "operations"


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actor")
    parser.add_argument("role", choices=["viewer", "approver", "revoke"])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--operations", action="store_true", help="Monitoring access only")
    group.add_argument(
        "--project-id", type=UUID, help="Synced project UUID for Jira dashboard access"
    )
    args = parser.parse_args()
    if args.operations and args.role == "approver":
        parser.error("Monitoring access is read-only")
    scope = OPERATIONS if args.operations else SCOPE
    token = secrets.token_urlsafe(32)
    with psycopg.connect(database_url()) as db:
        if args.project_id:
            if args.role == "approver":
                parser.error("Synced Jira projects are read-only")
            scope = f"jira:{args.project_id}"
            if (
                args.role == "viewer"
                and not db.execute(
                    "SELECT 1 FROM jira_sync_state WHERE project_id = %s", (args.project_id,)
                ).fetchone()
            ):
                parser.error("Project has no completed sync")
        if args.role == "revoke":
            db.execute(
                "DELETE FROM review_credentials WHERE actor = %s AND project_scope = %s",
                (args.actor, scope),
            )
            return
        db.execute(
            """
            INSERT INTO review_credentials (actor, project_scope, role, token_digest, expires_at)
            VALUES (%s, %s, %s, %s, now() + interval '8 hours')
            ON CONFLICT (actor, project_scope) DO UPDATE SET
                role = excluded.role, token_digest = excluded.token_digest,
                expires_at = excluded.expires_at
        """,
            (args.actor, scope, args.role, digest(token)),
        )
    print(token)


if __name__ == "__main__":
    main()
