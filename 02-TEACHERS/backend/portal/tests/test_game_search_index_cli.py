"""Explicit backfill stays read-only by default and refuses implicit databases."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class GameSearchIndexCliTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.script = Path(__file__).resolve().parents[1] / "scripts/index_game_search.py"

    def run_cli(self, *args, **environment):
        return subprocess.run([sys.executable, "-B", str(self.script), *args],
                              env={**os.environ, **environment}, capture_output=True, text=True, timeout=20)

    def legacy_game(self):
        game = self.fx.create_game("Legacy index fixture")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET validation_json=? WHERE game_id=?",
                            (json.dumps({"original_validation": "retain exactly"}), game["id"]))
        return game

    def test_plan_writes_nothing_and_apply_requires_the_reviewed_database_identity(self):
        game = self.legacy_game()
        before = self.fx.config.DB_PATH.read_bytes()
        plan = self.run_cli()
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        report = json.loads(plan.stdout)
        self.assertTrue(report["read_only"])
        self.assertEqual(report["missing"], 1)
        self.assertEqual(self.fx.config.DB_PATH.read_bytes(), before)
        self.assertNotEqual(self.run_cli("--apply").returncode, 0)
        self.assertNotEqual(self.run_cli("--apply", "--expect-database", "wrong-database").returncode, 0)
        self.assertEqual(self.fx.config.DB_PATH.read_bytes(), before)
        applied = self.run_cli("--apply", "--expect-database", report["database_identity"])
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        self.assertEqual(json.loads(applied.stdout)["updated"], 1)
        with self.fx.db() as db:
            metadata = json.loads(self.fx.fetchone(db, "SELECT validation_json FROM game_versions WHERE game_id=?", (game["id"],))["validation_json"])
        self.assertEqual(metadata["original_validation"], "retain exactly")
        self.assertIn("classboard_search", metadata)
        repeated = self.run_cli("--apply", "--expect-database", report["database_identity"])
        self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
        self.assertEqual(json.loads(repeated.stdout)["updated"], 0)

    def test_missing_database_is_never_created_by_plan_or_apply(self):
        missing = Path(self.fx.tmp.name) / "missing.sqlite3"
        for args in [(), ("--apply", "--expect-database", str(missing))]:
            response = self.run_cli(*args, DATABASE_PATH=str(missing))
            self.assertNotEqual(response.returncode, 0)
            self.assertFalse(missing.exists())

    def test_malformed_later_version_rolls_back_earlier_index_updates(self):
        first = self.legacy_game()
        second = self.fx.create_game("Malformed later version")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET validation_json='invalid json' WHERE game_id=?", (second["id"],))
        before = self.fx.config.DB_PATH.read_bytes()
        response = self.run_cli("--apply", "--expect-database", str(self.fx.config.DB_PATH))
        self.assertNotEqual(response.returncode, 0)
        self.assertEqual(self.fx.config.DB_PATH.read_bytes(), before)
        self.assertNotIn("retain exactly", response.stdout)
        self.assertNotIn("invalid json", response.stdout)
        with self.fx.db() as db:
            self.assertNotIn("classboard_search", self.fx.fetchone(db, "SELECT validation_json FROM game_versions WHERE game_id=?", (first["id"],))["validation_json"])


if __name__ == "__main__":
    unittest.main()
