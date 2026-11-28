"""Diagnostic reads must never initialise, repair or disclose account secrets."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class CatalogueDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        spec = importlib.util.spec_from_file_location("catalogue_diagnosis", Path(__file__).resolve().parents[1] / "scripts/diagnose_catalogue.py")
        self.diag = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.diag)

    def test_report_reconciles_draft_version_files_without_modification_or_secrets(self):
        game = self.fx.create_game("Private catalogue fixture", "draft")
        with self.fx.db() as db:
            before = "\n".join(db.iterdump())
        with patch("app.create_app", side_effect=AssertionError("Factory must not run")):
            with self.diag.readonly_db() as db:
                report = self.diag.inspect(db, creator="creator")
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("UPDATE games SET status='published'")
        with self.fx.db() as db:
            self.assertEqual("\n".join(db.iterdump()), before)
        result = report["games"][0]
        self.assertEqual(result["id"], game["id"])
        self.assertEqual(result["status"], "draft")
        self.assertFalse(result["publicly_listed_by_status"])
        self.assertTrue(result["version"]["entry_file"]["exists"])
        self.assertEqual(len(result["version"]["entry_file"]["sha256"]), 64)
        self.assertFalse(report["authoritative_live_source_verified"])
        text = json.dumps(report)
        for secret in ("password_hash", "@example.invalid", fixtures.PASSWORD, fixtures.HTML, "meta_json"):
            self.assertNotIn(secret, text)

    def test_missing_database_is_not_created_and_missing_creator_not_guessed(self):
        with self.diag.readonly_db() as db:
            report = self.diag.inspect(db, creator="UnknownFixture")
        self.assertEqual(report["games"], [])
        self.assertEqual(report["matching_creators"], [])
        path = self.fx.config.DB_PATH.parent / "does-not-exist.sqlite3"
        with patch.object(self.fx.config, "DB_PATH", path):
            with self.assertRaises(ValueError):
                with self.diag.readonly_db():
                    self.fail("Missing database must not open")
        self.assertFalse(path.exists())

    def test_unrestricted_inventory_refused_and_unsafe_file_is_not_read(self):
        game = self.fx.create_game()
        with self.diag.readonly_db() as db:
            with self.assertRaises(ValueError):
                self.diag.inspect(db)
        report = self.diag.file_evidence("/etc/passwd", game, 1)
        self.assertFalse(report["accessible"])

    def test_mysql_connection_starts_read_only_and_rolls_back_on_exception(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value = connection
        with patch.object(self.fx.config, "DATABASE_BACKEND", "mysql"), patch("app.db.get_engine", return_value=engine):
            with self.assertRaises(RuntimeError):
                with self.diag.readonly_db():
                    raise RuntimeError("Synthetic failure")
        connection.exec_driver_sql.assert_called_once_with("START TRANSACTION READ ONLY")
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()
