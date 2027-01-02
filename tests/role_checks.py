"""Run inside the migration container against an isolated Compose test database."""

import unittest
from uuid import uuid4

import httpx
import psycopg

from app.provision import passwords
from app.reviewer import SCOPE, digest
from app.settings import database_url
from app.sync import synchronize


class RoleChecks(unittest.TestCase):
    def setUp(self):
        self.services = {}
        for name, password in passwords().items():
            db = psycopg.connect(database_url(), user="guardian_" + name, password=password)
            self.addCleanup(db.close)
            self.services[name] = db

    def test_boundaries(self):
        for name, db in self.services.items():
            with self.subTest(service=name):
                self.assertEqual(
                    db.execute("""
                  SELECT current_user, rolsuper, rolcreatedb, rolcreaterole,
                         has_schema_privilege('public','CREATE')
                  FROM pg_roles WHERE rolname=current_user
                """).fetchone(),
                    ("guardian_" + name, False, False, False, False),
                )
                for statement in (
                    "DELETE FROM schema_migrations WHERE false",
                    "UPDATE review_events SET actor='x' WHERE false",
                    "UPDATE workflow_runs SET snapshot='{}' WHERE false",
                ):
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                        db.execute(statement)
                for table, owner in (
                    ("review_credentials", "reviewer"),
                    ("issues", "sync"),
                    ("worker_heartbeat", "worker"),
                    ("review_events", "api"),
                ):
                    self.assertEqual(
                        db.execute("SELECT has_table_privilege(%s,'INSERT')", (table,)).fetchone(),
                        (name == owner,),
                    )

    def test_credential_lookup(self):
        token = uuid4().hex
        admin = self.services["reviewer"]
        api = self.services["api"]
        admin.execute(
            """INSERT INTO review_credentials VALUES (%s,%s,%s,'viewer',now()+interval '1 hour')""",
            (digest(token), token, SCOPE),
        )
        admin.commit()
        try:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), api.transaction():
                api.execute("SELECT token_digest FROM review_credentials")
            self.assertEqual(
                api.execute("SELECT * FROM active_credential(%s)", (digest(token),)).fetchone(),
                (token, SCOPE, "viewer"),
            )
        finally:
            api.rollback()
            admin.execute("DELETE FROM review_credentials WHERE token_digest=%s", (digest(token),))
            admin.commit()

    def test_sync(self):
        def page(request):
            return httpx.Response(
                200,
                json={
                    "issues": [
                        {
                            "key": "ENG-1",
                            "fields": {
                                "project": {"key": "ENG"},
                                "summary": "Example",
                                "status": {"name": "Open"},
                                "updated": "2026-06-01T00:00:00Z",
                            },
                        }
                    ]
                },
            )

        db = self.services["sync"]
        cloud = uuid4()
        with (
            db.transaction(force_rollback=True),
            httpx.Client(transport=httpx.MockTransport(page)) as client,
        ):
            for _ in range(2):
                self.assertEqual(synchronize(db, client, cloud, "ENG"), 1)


if __name__ == "__main__":
    unittest.main()
