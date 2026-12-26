"""Run inside the API container against a transaction-local test schema."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from app.migrate import migrate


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


if __name__ == "__main__":
    unittest.main()
