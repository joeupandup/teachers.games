from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "preflight-tests-use-no-real-secret")

from scripts import preflight  # noqa: E402


class _DatabaseContext:
    def __enter__(self):
        return object()

    def __exit__(self, exc_type, exc, traceback):
        return False


class _SupportedVersion(tuple):
    major = 3
    minor = 12
    micro = 13


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.portal = root / "application" / "portal"
        self.portal.mkdir(parents=True)
        self.storage = root / "private-storage"
        self.storage.mkdir()
        staging_portal = "https://portal-staging.classboardgames.com"
        staging_terminal = (
            "https://classboard-terminal-worker-staging.joeupandup.workers.dev"
        )
        self.config = SimpleNamespace(
            BASE_PATH="",
            CBG_ENVIRONMENT="staging",
            PUBLIC_BASE_URL=staging_portal,
            PLAYER_BASE_URL="",
            DATABASE_BACKEND="mysql",
            STORAGE=self.storage,
            SESSION_COOKIE_SECURE=True,
            PORTAL_ORIGIN=staging_portal,
            STAGING_PORTAL_ORIGIN=staging_portal,
            TERMINAL_ORIGIN=staging_terminal,
            STAGING_TERMINAL_ORIGINS=(staging_terminal,),
            SESSION_COOKIE_NAME="__Host-cbg_portal_staging",
            SESSION_COOKIE_DOMAIN=None,
            SESSION_COOKIE_PATH="/",
            TERMINAL_LAUNCH_ENABLED=False,
            LAUNCH_HMAC_KEYRING={},
            LAUNCH_HMAC_ACTIVE_KID="",
            mail_ready=lambda: True,
        )

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _fetchone(_db, sql, _params=()):
        if "SELECT 1 AS ok" in sql:
            return {"ok": 1}
        raise AssertionError(f"Unexpected preflight SQL: {sql}")

    @staticmethod
    def _fetchall(_db, sql, _params=()):
        if "SELECT version FROM schema_migrations" in sql:
            return [{"version": 9}]
        raise AssertionError(f"Unexpected preflight SQL: {sql}")

    def _run(self):
        output = io.StringIO()
        with (
            mock.patch.object(preflight, "PORTAL", self.portal),
            mock.patch.object(preflight, "config", self.config),
            mock.patch.object(preflight, "get_db", return_value=_DatabaseContext()),
            mock.patch.object(preflight, "fetchone", side_effect=self._fetchone),
            mock.patch.object(preflight, "fetchall", side_effect=self._fetchall),
            mock.patch.object(preflight, "MIGRATIONS", ((9, "terminal", object()),)),
            mock.patch.object(preflight.sys, "version_info", _SupportedVersion((3, 12, 13))),
            mock.patch("sys.stdout", output),
        ):
            status = preflight.main()
        return status, json.loads(output.getvalue())

    def test_valid_isolated_staging_configuration_passes_named_checks(self):
        status, payload = self._run()
        self.assertEqual(status, 0)
        self.assertTrue(payload["ok"])
        checks = {item["name"]: item for item in payload["checks"]}
        for name in (
            "environment",
            "database_backend",
            "storage_private",
            "staging_portal_origin",
            "staging_terminal_origin",
            "staging_cookie_isolation",
            "terminal_launch_gate",
        ):
            self.assertTrue(checks[name]["ok"], name)
        self.assertIn(
            "lifecycle reconciliation is not implemented",
            checks["terminal_launch_gate"]["detail"],
        )

        for invalid_player in (
            "https://portal-staging.classboardgames.com:443/player",
            "https://play.example/%2e%2e/admin",
            "https://play.example\\evil",
        ):
            with self.subTest(invalid_player=invalid_player):
                self.config.PLAYER_BASE_URL = invalid_player
                invalid_status, invalid_payload = self._run()
                player_check = next(
                    item for item in invalid_payload["checks"]
                    if item["name"] == "player_origin"
                )
                self.assertEqual(invalid_status, 1)
                self.assertFalse(player_check["ok"])
        self.config.PLAYER_BASE_URL = ""

    def test_launch_gate_fails_closed_until_lifecycle_is_implemented(self):
        self.config.TERMINAL_LAUNCH_ENABLED = True
        status, payload = self._run()
        self.assertEqual(status, 1)
        self.assertFalse(payload["ok"])
        gate = next(
            item for item in payload["checks"] if item["name"] == "terminal_launch_gate"
        )
        self.assertFalse(gate["ok"])

    def test_migration_ledger_gap_fails_closed(self):
        output = io.StringIO()
        with (
            mock.patch.object(preflight, "PORTAL", self.portal),
            mock.patch.object(preflight, "config", self.config),
            mock.patch.object(preflight, "get_db", return_value=_DatabaseContext()),
            mock.patch.object(preflight, "fetchone", side_effect=self._fetchone),
            mock.patch.object(
                preflight,
                "fetchall",
                return_value=[{"version": 1}, {"version": 3}],
            ),
            mock.patch.object(
                preflight,
                "MIGRATIONS",
                ((1, "first", object()), (2, "second", object()), (3, "third", object())),
            ),
            mock.patch.object(preflight.sys, "version_info", _SupportedVersion((3, 12, 13))),
            mock.patch("sys.stdout", output),
        ):
            status = preflight.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(status, 1)
        schema = next(item for item in payload["checks"] if item["name"] == "schema")
        self.assertFalse(schema["ok"])


if __name__ == "__main__":
    unittest.main()
