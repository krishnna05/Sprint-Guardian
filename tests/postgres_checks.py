"""Run inside the migration container against PostgreSQL."""

import asyncio
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from fastapi import HTTPException
from psycopg import sql

from app.core import orchestrator as workflow
from app.demo import _snapshot, demo_reader
from app.integrations.mock_jira import AS_OF, SPRINT_END
from app.jira_dashboard import read_project
from app.migrate import migrate
from app.operations import snapshot
from app.reviewer import SCOPE, digest
from app.reviews import Decision, authorize, record
from app.sync import synchronize
from app.telemetry import logger


class MigrationTests(unittest.TestCase):
    def test_sync_recovery(self):
        migrate(self.db)
        cloud = uuid4()
        queries = []
        responses = []

        def handler(request):
            queries.append(request.url.params["jql"])
            return responses.pop(0)

        def page(key, day, **extra):
            fields = {
                "project": {"key": "ENG"},
                "status": {"name": "Open"},
                "updated": f"2026-06-0{day}T00:00:00Z",
                "summary": f"Day {day}",
                "components": [{"id": "17", "name": "Search"}],
                "assignee": {"accountId": "demo-user"},
                "customfield_42": 2.5,
            }
            return httpx.Response(200, json={"issues": [{"key": key, "fields": fields}], **extra})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            responses.extend([page("ENG-1", 2, nextPageToken="more"), httpx.Response(403)])
            with self.assertRaises(httpx.HTTPStatusError):
                synchronize(self.db, client, cloud, "ENG")
            self.assertIsNone(self.db.execute("SELECT * FROM jira_sync_state").fetchone())
            self.assertEqual(self.db.execute("SELECT count(*) FROM issues").fetchone()[0], 1)
            responses.extend([page("ENG-1", 1, nextPageToken="more"), page("ENG-2", 2)])
            self.assertEqual(synchronize(self.db, client, cloud, "ENG"), 2)
            self.assertNotIn("updated >=", queries[-1])
            responses.append(page("ENG-2", 3))
            synchronize(self.db, client, cloud, "ENG", "customfield_42")
            stored = self.db.execute("""
                SELECT assignee_id, story_points, custom_fields->'components'
                FROM issues WHERE issue_key = 'ENG-2'
            """).fetchone()
            self.assertEqual(stored, ("demo-user", 2.5, [{"id": "17", "name": "Search"}]))
            self.assertIn("updated >=", queries[-1])
            rows = self.db.execute("SELECT summary FROM issues ORDER BY issue_key").fetchall()
            self.assertEqual(rows, [("Day 2",), ("Day 3",)])

    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"])
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        self.db.execute("CREATE SCHEMA migration_test")
        self.db.execute("SET LOCAL search_path TO migration_test")

    def test_replay(self):
        migrate(self.db)
        self.db.execute("INSERT INTO organizations (name) VALUES ('Demo')")
        migrate(self.db)
        self.assertEqual(self.db.execute("SELECT name FROM organizations").fetchall(), [("Demo",)])

    def test_rollback(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / "001.sql").write_text("CREATE TABLE sample (id int)")
            (directory / "002.sql").write_text("SELECT 1 / 0")
            with self.assertRaises(psycopg.errors.DivisionByZero):
                migrate(self.db, directory)
            self.assertIsNone(self.db.execute("SELECT to_regclass('sample')").fetchone()[0])

    def test_project_boundary(self):
        migrate(self.db)
        first, second = self.db.execute("""
            INSERT INTO organizations (name) VALUES ('A'), ('B') RETURNING id
        """).fetchall()
        a, b = self.db.execute(
            """
            INSERT INTO projects (organization_id, project_key)
            VALUES (%s, 'ENG'), (%s, 'ENG') RETURNING id
        """,
            (first[0], second[0]),
        ).fetchall()
        self.db.execute(
            "INSERT INTO sprints (project_id, board_id, sprint_id, name) VALUES (%s, 1, 2, 'S')", a
        )
        self.db.execute(
            """
            INSERT INTO issues (project_id, issue_key, summary, status, updated_at)
            VALUES (%s, 'ENG-1', 'Example', 'Open', now())
        """,
            b,
        )
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.db.execute("INSERT INTO sprint_issues VALUES (%s, 1, 2, 'ENG-1')", a)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def connect(self):
        db = await psycopg.AsyncConnection.connect(os.environ["DATABASE_URL"])
        self.addAsyncCleanup(db.close)
        return db

    async def asyncSetUp(self):
        self.run_id = uuid4()
        self.db = await self.connect()
        self.snapshot = workflow.Snapshot(
            as_of=AS_OF,
            sprint_end=SPRINT_END,
            sprint=_snapshot(demo_reader(), "active"),
            history=_snapshot(demo_reader(), "closed"),
        )
        await workflow.create_run(self.db, self.run_id, self.snapshot)

    async def asyncTearDown(self):
        async with await psycopg.AsyncConnection.connect(os.environ["DATABASE_URL"]) as db:
            await db.execute("DELETE FROM workflow_runs WHERE id = %s", (self.run_id,))

    async def test_concurrent_resume_after_disconnect(self):
        self.assertTrue(await workflow.advance(self.db, self.run_id))
        await self.db.close()
        first, second = await self.connect(), await self.connect()
        saved = await workflow.get_run(first, self.run_id)
        self.assertEqual(saved.next_step, "balance")
        self.assertEqual(saved.attempts, 1)
        with patch.object(workflow, "execute_step", wraps=workflow.execute_step) as execute:
            runs = await asyncio.gather(
                workflow.resume(first, self.run_id), workflow.resume(second, self.run_id)
            )
            execute.assert_called_once()
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0].status, "completed")
        self.assertEqual(runs[0].attempts, 2)
        self.assertEqual(runs[0].results.health, saved.results.health)
        self.assertTrue(runs[0].results.balance.moves)

    async def test_retry_preserves_snapshot(self):
        with self.assertLogs(logger, level="ERROR"):
            with patch.object(workflow, "execute_step", side_effect=RuntimeError("test")):
                failed = await workflow.resume(self.db, self.run_id)
        self.assertEqual((failed.status, failed.next_step), ("failed", "health"))
        self.snapshot.sprint.clear()
        await workflow.create_run(self.db, self.run_id, self.snapshot)
        done = await workflow.resume(self.db, self.run_id)
        self.assertEqual(done.results.health.total, 50)
        self.assertEqual(done.attempts, 3)
        self.assertEqual(done, await workflow.resume(self.db, self.run_id))
        self.assertIsNone(await workflow.resume(self.db, uuid4()))


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Isolate queued runs from the real Compose worker.
        self.schema = sql.Identifier("queue_test_" + uuid4().hex)
        self.db, self.other = await asyncio.gather(self.connect(), self.connect())
        await self.db.execute(sql.SQL("CREATE SCHEMA {}").format(self.schema))
        self.addAsyncCleanup(self.cleanup_schema)
        for db in (self.db, self.other):
            await db.execute(sql.SQL("SET search_path TO {}").format(self.schema))
        await self.db.execute(
            "CREATE TABLE workflow_runs (LIKE public.workflow_runs INCLUDING ALL)"
        )
        await self.db.execute(
            "CREATE TABLE workflow_attempts (LIKE public.workflow_attempts INCLUDING ALL)"
        )
        await self.db.execute(
            "CREATE TABLE worker_heartbeat (LIKE public.worker_heartbeat INCLUDING ALL)"
        )
        self.key = uuid4()
        self.snapshot = workflow.Snapshot(
            as_of=AS_OF,
            sprint_end=SPRINT_END,
            sprint=_snapshot(demo_reader(), "active"),
            history=_snapshot(demo_reader(), "closed"),
        )
        await workflow.create_run(self.db, self.key, self.snapshot, queued=True)

    async def connect(self):
        db = await psycopg.AsyncConnection.connect(os.environ["DATABASE_URL"], autocommit=True)
        self.addAsyncCleanup(db.close)
        return db

    async def cleanup_schema(self):
        await self.db.close()
        await self.other.execute(
            sql.SQL("DROP TABLE IF EXISTS {}.worker_heartbeat").format(self.schema)
        )
        await self.other.execute(
            sql.SQL("DROP TABLE IF EXISTS {}.workflow_attempts").format(self.schema)
        )
        await self.other.execute(
            sql.SQL("DROP TABLE IF EXISTS {}.workflow_runs").format(self.schema)
        )
        await self.other.execute(sql.SQL("DROP SCHEMA {}").format(self.schema))

    async def make_due(self):
        await self.db.execute("UPDATE workflow_runs SET next_attempt_at = now()")

    async def test_worker_disconnect(self):
        await workflow.create_run(self.db, self.key, self.snapshot, queued=True)
        await self.db.execute("BEGIN")
        await self.db.execute("SELECT id FROM workflow_runs FOR UPDATE")
        self.assertFalse(await asyncio.wait_for(workflow.process_one(self.other), timeout=2))
        await self.db.close()
        self.assertTrue(await workflow.process_one(self.other))
        self.assertTrue(await workflow.process_one(self.other))
        self.assertFalse(await workflow.process_one(self.other))
        run = await workflow.get_run(self.other, self.key)
        self.assertEqual((run.status, run.attempts), ("completed", 2))
        self.assertIsNone(run.next_attempt_at)

    async def test_monitoring(self):
        before = await snapshot(self.db)
        self.assertEqual(before["due"], 1)
        self.assertFalse(before["worker_up"])
        self.assertEqual(before["steps"], [])
        await self.db.execute("INSERT INTO worker_heartbeat VALUES ('queue', now())")
        await workflow.process_one(self.db)
        with self.assertLogs(logger, level="ERROR") as captured:
            with patch.object(workflow, "execute_step", side_effect=ValueError("secret-text")):
                await workflow.process_one(self.db)
        self.assertNotIn("secret-text", str(captured.output))
        after = await snapshot(self.db)
        self.assertTrue(after["worker_up"])
        self.assertEqual(after["steps"][0]["retries"], 1)
        self.assertEqual(after["steps"][1]["successes"], 1)
        await self.db.execute("UPDATE worker_heartbeat SET last_seen = now() - interval '1 minute'")
        await self.db.execute(
            "UPDATE workflow_attempts SET finished_at = now() - interval '25 hours'"
        )
        stale = await snapshot(self.db)
        self.assertFalse(stale["worker_up"])
        self.assertEqual(stale["steps"], [])

    async def test_retry_from_checkpoint(self):
        await workflow.process_one(self.db)
        with self.assertLogs(logger, level="ERROR"):
            with patch.object(workflow, "execute_step", side_effect=RuntimeError):
                await workflow.process_one(self.db)
        waiting = await workflow.get_run(self.db, self.key)
        self.assertEqual((waiting.next_step, waiting.consecutive_failures), ("balance", 1))
        self.assertFalse(await workflow.process_one(self.other))
        self.assertEqual(await workflow.resume(self.other, self.key), waiting)
        await self.make_due()
        await workflow.process_one(self.other)
        done = await workflow.get_run(self.db, self.key)
        self.assertEqual(done.results.health, waiting.results.health)
        self.assertEqual(
            (done.status, done.attempts, done.consecutive_failures), ("completed", 3, 0)
        )

    async def test_retry_limit(self):
        with self.assertLogs(logger, level="ERROR"):
            with patch.object(workflow, "execute_step", side_effect=RuntimeError):
                for attempt in range(3):
                    await self.make_due()
                    self.assertTrue(await workflow.process_one(self.db))
                    run = await workflow.get_run(self.db, self.key)
                    if attempt < 2:
                        delay = (run.next_attempt_at - run.updated_at).total_seconds()
                        self.assertAlmostEqual(delay, 2 ** (attempt + 1), delta=0.1)
        self.assertEqual((run.status, run.consecutive_failures), ("failed", 3))
        self.assertFalse(await workflow.process_one(self.db))
        self.assertEqual((await workflow.resume(self.db, self.key)).status, "completed")


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_project_visibility(self):
        with self.assertRaises(HTTPException) as denied:
            await read_project(self.db, self.token)
        self.assertEqual(denied.exception.status_code, 403)
        for name in ("first", "other"):
            cursor = await self.db.execute(
                """
                WITH org AS (INSERT INTO organizations (name) VALUES (%s) RETURNING id)
                INSERT INTO projects (organization_id, project_key)
                SELECT id, 'ENG' FROM org RETURNING id
            """,
                (name,),
            )
            project = (await cursor.fetchone())[0]
            if name == "first":
                await self.db.execute(
                    """
                    UPDATE review_credentials SET role='viewer', project_scope=%s WHERE token_digest=%s
                """,
                    (f"jira:{project}", digest(self.token)),
                )
                with self.assertRaises(HTTPException) as waiting:
                    await read_project(self.db, self.token)
                self.assertEqual(waiting.exception.status_code, 409)
            await self.db.execute("INSERT INTO jira_sync_state VALUES (%s, now())", (project,))
            await self.db.execute(
                """
                INSERT INTO issues (project_id, issue_key, summary, status, updated_at)
                VALUES (%s, 'ENG-1', %s, 'Open', now()), (%s, 'ENG-2', 'Test', 'Done', now())
            """,
                (project, name, project),
            )
        result = await read_project(self.db, self.token, "FiRsT", "Open")
        self.assertEqual(result.statuses, {"Open": 1, "Done": 1})
        self.assertEqual((result.matches, result.issues[0].summary), (1, "first"))
        self.assertEqual((await read_project(self.db, self.token, offset=2)).issues, [])

    async def asyncSetUp(self):
        self.db = await psycopg.AsyncConnection.connect(os.environ["DATABASE_URL"])
        self.addAsyncCleanup(self.db.close)
        self.addAsyncCleanup(self.db.rollback)
        await self.db.execute("SELECT 1")  # Keep every fixture and decision inside one rollback.
        self.key = uuid4()
        self.token = str(uuid4())
        self.actor = str(uuid4())
        await self.db.execute(
            """
            INSERT INTO review_credentials (token_digest, actor, role, project_scope, expires_at)
            VALUES (%s, %s, 'approver', %s, now() + interval '1 hour')
        """,
            (digest(self.token), self.actor, SCOPE),
        )
        await workflow.create_run(
            self.db,
            self.key,
            workflow.Snapshot(
                as_of=AS_OF,
                sprint_end=SPRINT_END,
                sprint=_snapshot(demo_reader(), "active"),
                history=_snapshot(demo_reader(), "closed"),
            ),
        )

    async def test_permissions(self):
        for role, scope, valid, status in [
            ("viewer", SCOPE, True, 403),
            ("approver", "other:ENG", True, 403),
            ("approver", SCOPE, False, 401),
        ]:
            await self.db.execute(
                """
                UPDATE review_credentials SET role = %s, project_scope = %s,
                    expires_at = CASE WHEN %s THEN now() + interval '1 hour' ELSE now() END
                WHERE token_digest = %s
            """,
                (role, scope, valid, digest(self.token)),
            )
            with self.assertRaises(HTTPException) as denied:
                await authorize(self.db, self.token, write=True)
            self.assertEqual(denied.exception.status_code, status)
            if role == "viewer":
                self.assertEqual(await authorize(self.db, self.token, write=False), self.actor)

    async def test_bound_decisions(self):
        run = await workflow.resume(self.db, self.key)
        for move, outcome in zip(run.results.balance.moves, ("approved", "rejected")):
            body = Decision(
                current_owner=move.current_owner,
                proposed_owner=move.proposed_owner,
                decision=outcome,
                reason="Synthetic review",
            )
            args = self.db, self.token, self.key, move.issue_key
            with self.assertRaises(HTTPException) as mismatch:
                await record(*args, body.model_copy(update={"proposed_owner": "other"}))
            self.assertEqual(mismatch.exception.status_code, 409)
            event = await record(*args, body)
            self.assertEqual((event.actor, event.decision), (self.actor, outcome))
            with self.assertRaises(HTTPException) as duplicate:
                await record(*args, body)
            self.assertEqual(duplicate.exception.status_code, 409)
        for statement in (
            "UPDATE review_events SET reason = 'changed'",
            "DELETE FROM review_events",
        ):
            with self.assertRaises(psycopg.errors.RaiseException):
                async with self.db.transaction():
                    await self.db.execute(statement + " WHERE run_id = %s", (self.key,))
        self.assertEqual(await workflow.get_run(self.db, self.key), run)


if __name__ == "__main__":
    unittest.main()
