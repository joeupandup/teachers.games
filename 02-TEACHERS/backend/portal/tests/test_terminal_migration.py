from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path


os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "migration-tests-use-no-real-secret")

from app.migrations import _m009_terminal_runs  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]


class TerminalMigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(
            """
            CREATE TABLE users (id INTEGER PRIMARY KEY);
            CREATE TABLE games (
              id INTEGER PRIMARY KEY,
              owner_id INTEGER NOT NULL REFERENCES users(id)
            );
            INSERT INTO users(id) VALUES (1), (2);
            INSERT INTO games(id, owner_id) VALUES (10, 1), (20, 2);
            """
        )
        _m009_terminal_runs(self.db)

    def tearDown(self):
        self.db.close()

    def insert_run(self, run_id, owner_id, game_id, status="created"):
        self.db.execute(
            """INSERT INTO sandbox_runs(
                 run_id,owner_id,game_id,user_subject,status,allowed_scopes_json,
                 launch_kid,launch_jti_hash,launch_issued_at,launch_expires_at,
                 max_expires_at,created_at,updated_at
               ) VALUES (?,?,?,?,?,'["terminal:connect"]','stage_2026',?,?,?,?,?,?)""",
            (
                run_id, owner_id, game_id, f"subject_{run_id}", status,
                (run_id.encode().hex() + "0" * 64)[:64],
                "2026-08-26T00:00:00Z", "2026-08-26T00:05:00Z",
                "2026-08-26T08:00:00Z", "2026-08-26T00:00:00Z",
                "2026-08-26T00:00:00Z",
            ),
        )

    def test_migration_is_idempotent_and_creates_both_tables(self):
        _m009_terminal_runs(self.db)
        tables = {
            row[0] for row in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertTrue({"sandbox_runs", "sandbox_snapshots"} <= tables)

    def test_one_active_run_per_owner_but_cross_owner_isolated(self):
        self.insert_run("run-0000000000001", 1, 10)
        self.insert_run("run-0000000000002", 2, 20)
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_run("run-0000000000003", 1, 10)
        self.db.rollback()
        self.insert_run("run-0000000000001", 1, 10)
        self.db.execute(
            "UPDATE sandbox_runs SET status='stopped' WHERE run_id='run-0000000000001'"
        )
        self.insert_run("run-0000000000003", 1, 10)
        self.assertEqual(
            2,
            self.db.execute(
                "SELECT count(*) FROM sandbox_runs WHERE owner_id=1"
            ).fetchone()[0],
        )

    def test_fresh_schemas_include_partial_and_generated_owner_guards(self):
        sqlite_schema = (ROOT / "app" / "schema.sql").read_text(encoding="utf-8")
        mysql_schema = (ROOT / "app" / "schema_mysql.sql").read_text(encoding="utf-8")
        self.assertIn("uq_sandbox_runs_one_active_owner", sqlite_schema)
        self.assertIn("WHERE status IN", sqlite_schema)
        self.assertIn("active_owner_id", mysql_schema)
        self.assertIn("GENERATED ALWAYS", mysql_schema)
        self.assertIn("uq_sandbox_runs_one_active_owner", mysql_schema)
        self.assertIn("uq_games_id_owner", mysql_schema)
        self.assertIn("uq_sandbox_runs_identity", mysql_schema)
        self.assertIn("FOREIGN KEY (game_id, owner_id)", mysql_schema)
        self.assertIn("FOREIGN KEY (run_id, owner_id, game_id)", mysql_schema)
        self.assertNotIn("object_key VARCHAR(1024)", mysql_schema)
        self.assertNotIn("manifest_key VARCHAR(1024)", mysql_schema)

    def test_run_and_snapshot_ownership_tuples_are_enforced(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert_run("run-cross-owner-001", 2, 10)
        self.db.rollback()

        self.insert_run("run-valid-owner-001", 1, 10)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """INSERT INTO sandbox_snapshots(
                     snapshot_id,run_id,owner_id,game_id,version_number,
                     object_key,manifest_key,content_sha256,byte_size,file_count,
                     status,created_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "snapshot-cross-owner-001",
                    "run-valid-owner-001",
                    2,
                    20,
                    1,
                    "owners/2/games/20/versions/1/game.zip",
                    "owners/2/games/20/versions/1/manifest.json",
                    "a" * 64,
                    1,
                    1,
                    "ready",
                    "2026-08-26T00:00:00Z",
                ),
            )


if __name__ == "__main__":
    unittest.main()
