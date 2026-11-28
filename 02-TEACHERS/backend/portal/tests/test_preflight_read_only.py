"""Subprocess regressions for preflight's filesystem and SQLite boundaries."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEST_SECRET = "preflight-only-fixture-key-91b2c3d4e5f6"
TEST_SMTP_PASSWORD = "preflight-only-mail-credential-7g8h9i"


class PreflightReadOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cbg-preflight-read-only-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.storage = self.root / "private-storage"
        # URI metacharacters must remain part of the filename, not options.
        self.database = self.storage / "database ?mode=rw#private.sqlite3"

    def _run(self, code=None):
        env = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        env.update(
            CBG_SKIP_DOTENV="1",
            CBG_DEV="0",
            CBG_ENVIRONMENT="staging",
            SECRET_KEY=TEST_SECRET,
            PUBLIC_BASE_URL="https://portal-staging.classboardgames.com",
            PORTAL_ORIGIN="https://portal-staging.classboardgames.com",
            PORTAL_RELEASE="preflight-read-only-test",
            TERMINAL_ORIGIN="https://classboard-terminal-worker-staging.joeupandup.workers.dev",
            TERMINAL_LAUNCH_ENABLED="0",
            SESSION_COOKIE_SECURE="1",
            BASE_PATH="",
            DATABASE_URL="",
            DATABASE_PATH=str(self.database),
            STORAGE_ROOT=str(self.storage),
            SQLITE_ENABLE_WAL="1",
            SMTP_PASSWORD=TEST_SMTP_PASSWORD,
        )
        command = [sys.executable, "-B"]
        command += ["-c", code] if code else [str(ROOT / "scripts/preflight.py")]
        completed = subprocess.run(
            command, cwd=ROOT, env=env, capture_output=True, text=True,
            check=False, timeout=30,
        )
        output = completed.stdout + completed.stderr
        for private_value in (TEST_SECRET, TEST_SMTP_PASSWORD, str(self.database)):
            self.assertNotIn(private_value, output)
        self.assertEqual(completed.stderr, "", completed.stderr)
        return completed, json.loads(completed.stdout)

    @staticmethod
    def _checks(payload):
        return {item["name"]: item for item in payload["checks"]}

    def _seed_database(self, *, live_wal=False):
        self.storage.mkdir()
        db = sqlite3.connect(self.database)
        self.addCleanup(db.close)
        if live_wal:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO schema_migrations VALUES (1)")
        db.execute("CREATE TABLE preserved_data (value TEXT)")
        db.execute("INSERT INTO preserved_data VALUES ('keep this row')")
        db.commit()
        return db

    def test_missing_database_and_storage_remain_absent(self):
        completed, payload = self._run()
        checks = self._checks(payload)
        self.assertEqual(completed.returncode, 1)
        self.assertFalse(checks["database"]["ok"])
        self.assertFalse(checks["schema"]["ok"])
        self.assertFalse(checks["storage"]["ok"])
        self.assertFalse(self.storage.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_existing_database_rejects_writes_and_preserves_files_and_journal_mode(self):
        db = self._seed_database()
        db.close()
        before = self.database.read_bytes()
        completed, payload = self._run(
            "import sqlite3\n"
            "from scripts import preflight\n"
            "with preflight._diagnostic_db() as db:\n"
            "    try:\n"
            "        db.execute('CREATE TABLE unexpected_write (value TEXT)')\n"
            "    except sqlite3.OperationalError:\n"
            "        pass\n"
            "    else:\n"
            "        raise AssertionError('diagnostic connection allowed a write')\n"
            "raise SystemExit(preflight.main())\n"
        )
        self.assertEqual(completed.returncode, 1)  # SQLite is never production-ready.
        self.assertTrue(self._checks(payload)["database"]["ok"])
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(list(self.storage.iterdir()), [self.database])
        with sqlite3.connect(self.database) as verify:
            self.assertEqual(verify.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(verify.execute("SELECT value FROM preserved_data").fetchone()[0], "keep this row")

    def test_live_wal_commits_are_visible_without_changing_database_or_wal(self):
        db = self._seed_database(live_wal=True)
        wal = Path(str(self.database) + "-wal")
        before = (self.database.read_bytes(), wal.read_bytes())
        completed, payload = self._run()
        self.assertEqual(completed.returncode, 1)
        self.assertTrue(self._checks(payload)["database"]["ok"])
        self.assertEqual((self.database.read_bytes(), wal.read_bytes()), before)
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_application_startup_still_initializes_storage_and_database(self):
        completed, payload = self._run(
            "import json\n"
            "from app import create_app\n"
            "app = create_app()\n"
            "print(json.dumps({'created': app is not None}))\n"
        )
        self.assertEqual(completed.returncode, 0)
        self.assertTrue(payload["created"])
        self.assertTrue(self.database.is_file())
        for name in ("uploads", "games", "sources", "logs", "backups"):
            self.assertTrue((self.storage / name).is_dir(), name)


if __name__ == "__main__":
    unittest.main()
