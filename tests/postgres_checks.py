"""Run inside the API container against PostgreSQL."""

import asyncio
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg

from app.migrate import migrate
from app.core import orchestrator as workflow
from app.demo import _snapshot, demo_reader
from app.integrations.mock_jira import AS_OF, SPRINT_END


class MigrationTests(unittest.TestCase):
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
        self.assertEqual(self.db.execute("SELECT name FROM organizations").fetchall(), [('Demo',)])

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
        a, b = self.db.execute("""
            INSERT INTO projects (organization_id, project_key)
            VALUES (%s, 'ENG'), (%s, 'ENG') RETURNING id
        """, (first[0], second[0])).fetchall()
        self.db.execute("INSERT INTO sprints (project_id, board_id, sprint_id, name) VALUES (%s, 1, 2, 'S')", a)
        self.db.execute("""
            INSERT INTO issues (project_id, issue_key, summary, status, updated_at)
            VALUES (%s, 'ENG-1', 'Example', 'Open', now())
        """, b)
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
            as_of=AS_OF, sprint_end=SPRINT_END, sprint=_snapshot(demo_reader(), "active"),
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
        with self.assertLogs(workflow.logger, level="ERROR"):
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


if __name__ == "__main__":
    unittest.main()
