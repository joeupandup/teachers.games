import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicationMigrationTests(unittest.TestCase):
    def setUp(self):
        from app import migrations

        self.migrations = migrations
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "fixture.sqlite3"
        with sqlite3.connect(self.path) as db:
            db.executescript((ROOT / "app/schema.sql").read_text())
            for version, name, apply in migrations.MIGRATIONS:
                if version == 22:
                    continue
                db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)")
                apply(db)
                db.execute("INSERT INTO schema_migrations VALUES (?,?,'fixture')", (version, name))

    def test_pb2_applies_to_a_later_ledger_and_only_increments_on_status_changes(self):
        from app.publication_schema import TABLES

        with sqlite3.connect(self.path) as db:
            self.assertEqual(self.migrations.run_migrations(db), [22])
            self.migrations._m022_publication(db)
            self.assertEqual(self.migrations.run_migrations(db), [])
            self.assertEqual([db.execute(f"PRAGMA foreign_key_list({table})").fetchall() for table in TABLES],
                             [[] for _ in TABLES])
            db.execute("INSERT INTO users(id,username,email,password_hash,created_at,updated_at) VALUES (7,'test','test@example.test','fixture','t','t')")
            db.execute("INSERT INTO licences(id,slug,name,summary) VALUES (91,'fixture','Fixture','')")
            db.execute("INSERT INTO games(id,public_id,owner_id,slug,title,licence_id,created_at,updated_at) VALUES (8,'fixture','7','fixture','Fixture',91,'t','t')")
            for table, identity, middle in (("games", 8, "published"), ("users", 7, "suspended")):
                initial = db.execute(f"SELECT status FROM {table} WHERE id=?", (identity,)).fetchone()[0]
                for status in (initial, middle, middle, initial):
                    db.execute(f"UPDATE {table} SET status=? WHERE id=?", (status, identity))
                self.assertEqual(db.execute(f"SELECT status_serial FROM {table} WHERE id=?", (identity,)).fetchone(), (2,))

    def test_s26_mariadb_reversal_exports_before_first_ddl(self):
        from scripts.rollback_publication import reverse

        target = self.path.with_suffix(".mariadb.jsonl")
        class Result(list):
            def fetchone(self):
                return (1,)

        class Fake:
            def __init__(self):
                self.statements = []

            def execute(self, sql, args=()):
                if sql.startswith(("DROP", "ALTER", "DELETE")):
                    assert target.is_file() and json.loads(target.read_text().splitlines()[0])["migration"] == 22
                self.statements.append(sql)
                return Result()

        db = Fake()
        reverse(db, target, drop=True)
        self.assertTrue(any(sql.startswith("DROP TRIGGER") for sql in db.statements))
        self.assertIn("DELETE FROM schema_migrations WHERE version=? AND name=?", db.statements)

    def test_pb3_reversal_requires_an_export_and_preserves_later_ledger(self):
        from app.publication_schema import COLUMNS

        with sqlite3.connect(self.path) as db:
            self.migrations.run_migrations(db)
            db.execute("INSERT INTO users(id,username,email,password_hash,created_at,updated_at) VALUES (7,'test','test@example.test','fixture','t','t')")
            db.execute("INSERT INTO licences(id,slug,name,summary) VALUES (91,'fixture','Fixture','')")
            db.execute("INSERT INTO games(id,public_id,owner_id,slug,title,licence_id,created_at,updated_at) VALUES (8,'fixture',7,'fixture','Fixture',91,'t','t')")
            db.execute("UPDATE users SET status='active' WHERE id=7")
            db.execute("UPDATE games SET status='published' WHERE id=8")
            db.execute("INSERT INTO game_versions(id,game_id,version_number,created_at,created_by) VALUES (9,8,1,'t',7)")
            db.execute("""INSERT INTO reports(id,game_id,reporter_id,reason,created_at,version_number,release_digest)
                VALUES (10,8,7,'Privacy','t',1,?)""", ("2" * 64,))
            selected = {table: ",".join(row[1] for row in db.execute(f"PRAGMA table_info({table})")
                                        if row[1] not in COLUMNS.get(table, ()))
                        for table in ("users", "games", "game_versions", "reports")}
            before = {table: db.execute(f"SELECT {cols} FROM {table} ORDER BY id").fetchall()
                      for table, cols in selected.items()}
            db.execute("INSERT INTO publication_state(state_key,value_bytes) VALUES ('fixture',?)", (b'\x00\xff',))
        target = self.path.with_suffix(".jsonl")
        cli = [sys.executable, "-B", str(ROOT / "scripts/rollback_publication.py"), "--sqlite", str(self.path)]
        drop = ["--drop", "--confirm", "reverse publication migration 22"]
        self.assertNotEqual(subprocess.run(cli + drop, capture_output=True).returncode, 0)
        target.write_text("existing")
        self.assertNotEqual(subprocess.run(cli + drop + ["--export", str(target)], capture_output=True).returncode, 0)
        self.assertEqual(target.read_text(), "existing")
        target.unlink()
        result = subprocess.run(cli + drop + ["--export", str(target)], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        rows = [json.loads(line) for line in target.read_text().splitlines()]
        self.assertEqual(rows[1]["row"]["value_bytes"], {"base64": "AP8="})
        self.assertIn({"table": "pub_export_reports", "row": {"id": 10, "version_number": 1, "release_digest": "2" * 64}}, rows)
        self.assertIn({"table": "pub_export_games", "row": {"id": 8, "status_serial": 1}}, rows)
        self.assertIn({"table": "pub_export_users", "row": {"id": 7, "status_serial": 1}}, rows)
        with sqlite3.connect(self.path) as db:
            self.assertEqual({table: db.execute(f"SELECT {cols} FROM {table} ORDER BY id").fetchall()
                              for table, cols in selected.items()}, before)
            self.assertEqual(db.execute("SELECT version FROM schema_migrations WHERE version>=22").fetchall(),
                             [(23,), (24,), (25,), (26,), (27,), (28,), (29,), (30,)])
            self.assertNotIn("status_serial", [row[1] for row in db.execute("PRAGMA table_info(games)")])
            self.assertEqual(self.migrations.run_migrations(db), [22])
