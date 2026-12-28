"""Local administrator CLI. Issuing a new credential replaces the previous one."""

import argparse
import hashlib
import os
import secrets

import psycopg

SCOPE = "demo:ENG"


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("actor")
    parser.add_argument("role", choices=["viewer", "approver", "revoke"])
    args = parser.parse_args()
    token = secrets.token_urlsafe(32)
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        if args.role == "revoke":
            db.execute("DELETE FROM review_credentials WHERE actor = %s AND project_scope = %s",
                       (args.actor, SCOPE))
            return
        db.execute("""
            INSERT INTO review_credentials (actor, project_scope, role, token_digest, expires_at)
            VALUES (%s, %s, %s, %s, now() + interval '8 hours')
            ON CONFLICT (actor, project_scope) DO UPDATE SET
                role = excluded.role, token_digest = excluded.token_digest,
                expires_at = excluded.expires_at
        """, (args.actor, SCOPE, args.role, digest(token)))
    print(token)


if __name__ == "__main__":
    main()
