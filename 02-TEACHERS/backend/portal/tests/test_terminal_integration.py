from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
STAGING_PORTAL = "https://portal-staging.classboardgames.com"
STAGING_TERMINAL = "https://classboard-terminal-worker-staging.joeupandup.workers.dev"
FLASK_TEST_SECRET = "integration-only-flask-secret-material-0001"
LAUNCH_TEST_SECRET = "integration-only-launch-secret-material-0002"


class TerminalIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.environment = {
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "0",
            "CBG_ENVIRONMENT": "staging",
            "SECRET_KEY": FLASK_TEST_SECRET,
            "BASE_PATH": "",
            "PUBLIC_BASE_URL": STAGING_PORTAL,
            "PORTAL_ORIGIN": STAGING_PORTAL,
            "PORTAL_RELEASE": "terminal-integration-test",
            "TERMINAL_ORIGIN": STAGING_TERMINAL,
            "TERMINAL_LAUNCH_ENABLED": "0",
            "LAUNCH_HMAC_KEYRING": json.dumps({"stage_2026": LAUNCH_TEST_SECRET}),
            "LAUNCH_HMAC_ACTIVE_KID": "stage_2026",
            "SESSION_COOKIE_SECURE": "1",
            "STORAGE_ROOT": str(Path(self.tmp.name) / "storage"),
            "DATABASE_PATH": str(Path(self.tmp.name) / "portal.sqlite3"),
            "DATABASE_URL": "",
            "MAIL_ENABLED": "0",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
        }
        self.patch = mock.patch.dict(os.environ, self.environment, clear=True)
        self.patch.start()
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        from app import create_app

        self.app = create_app()
        from app import config

        self.launch_patch = mock.patch.object(config, "TERMINAL_LAUNCH_ENABLED", True)
        self.launch_patch.start()
        self.client = self.app.test_client()
        self.owner_id, self.owner_game_id = self._create_user_and_game("owner_one", "Owner Game")
        self.other_id, self.other_game_id = self._create_user_and_game("owner_two", "Other Game")

    def tearDown(self):
        self.launch_patch.stop()
        self.patch.stop()
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        self.tmp.cleanup()

    def _create_user_and_game(self, username, title, role="teacher"):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(
                     username,email,password_hash,display_name,role,status,
                     email_verified_at,auth_version,created_at,updated_at
                   ) VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    username,
                    f"{username}@example.test",
                    hash_password("SecurePass!23"),
                    username,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            user = fetchone(db, "SELECT id FROM users WHERE username=?", (username,))
            licence = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")
            public_id = f"game_{username}_0001"
            cursor = execute(
                db,
                """INSERT INTO games(
                     public_id,slug,owner_id,title,description,status,licence_id,
                     ingest_path,current_version,created_at,updated_at
                   ) VALUES (?,?,?,?,?,'draft',?,'paste',1,?,?)""",
                (
                    public_id,
                    username.replace("_", "-"),
                    user["id"],
                    title,
                    "test",
                    licence["id"],
                    now,
                    now,
                ),
            )
            return int(user["id"]), int(cursor.lastrowid)

    def _authenticated(self, user_id):
        client = self.app.test_client()
        from app.services.auth_service import persist_login_session

        with client.session_transaction() as session:
            persist_login_session(
                session, user_id, auth_version=1, csrf="terminal-test-csrf-token"
            )
        return client

    def _launch(self, client, game_id):
        return client.post(
            f"/dashboard/games/{game_id}/terminal",
            data={"csrf_token": "terminal-test-csrf-token"},
        )

    def test_owner_launch_creates_hashed_run_and_post_only_handoff(self):
        response = self._launch(self._authenticated(self.owner_id), self.owner_game_id)
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        match = re.search(r'name="capability" value="([A-Za-z0-9_.-]+)"', body)
        self.assertIsNotNone(match)
        token = match.group(1)
        self.assertIn(f'action="{STAGING_TERMINAL}/v1/launch"', body)
        self.assertNotIn(f"{STAGING_TERMINAL}/v1/launch?", body)
        self.assertIsNone(response.headers.get("Location"))
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertIn(f"form-action {STAGING_TERMINAL}", response.headers["Content-Security-Policy"])
        self.assertNotIn(LAUNCH_TEST_SECRET, body)
        response.close()

        payload_segment = token.split(".")[1]
        payload = json.loads(
            base64.urlsafe_b64decode(payload_segment + "=" * (-len(payload_segment) % 4))
        )
        from app.db import fetchone, get_db

        with get_db() as db:
            run = fetchone(db, "SELECT * FROM sandbox_runs WHERE owner_id=?", (self.owner_id,))
            event = fetchone(
                db,
                "SELECT * FROM audit_events WHERE action='sandbox.run.create' AND actor_id=?",
                (self.owner_id,),
            )
        self.assertEqual(run["game_id"], self.owner_game_id)
        self.assertEqual(run["status"], "created")
        self.assertEqual(run["network_mode"], "off")
        self.assertEqual(run["launch_jti_hash"], hashlib.sha256(payload["jti"].encode()).hexdigest())
        self.assertNotEqual(run["launch_jti_hash"], payload["jti"])
        self.assertNotIn(token, event["meta_json"])
        self.assertNotIn(payload["jti"], event["meta_json"])

    def test_cross_user_launch_cannot_access_or_overwrite_game(self):
        response = self._launch(self._authenticated(self.other_id), self.owner_game_id)
        self.assertEqual(response.status_code, 404)
        response.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sandbox_runs"))

    def test_one_active_run_guard_is_owner_bound(self):
        owner = self._authenticated(self.owner_id)
        first = self._launch(owner, self.owner_game_id)
        self.assertEqual(first.status_code, 200)
        first.close()
        second = self._launch(owner, self.owner_game_id)
        self.assertEqual(second.status_code, 409)
        second.close()

        other = self._launch(self._authenticated(self.other_id), self.other_game_id)
        self.assertEqual(other.status_code, 200)
        other.close()

    def test_non_teacher_and_disabled_gate_fail_before_run_creation(self):
        admin_id, admin_game_id = self._create_user_and_game("admin_user", "Admin Game", role="admin")
        denied = self._launch(self._authenticated(admin_id), admin_game_id)
        self.assertEqual(denied.status_code, 403)
        denied.close()

        from app import config
        with mock.patch.object(config, "TERMINAL_LAUNCH_ENABLED", False):
            disabled = self._launch(self._authenticated(self.owner_id), self.owner_game_id)
        self.assertEqual(disabled.status_code, 404)
        disabled.close()
        from app.db import fetchone, get_db

        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sandbox_runs"))

    def test_auth_csrf_and_teacher_status_fail_closed_before_run_creation(self):
        anonymous = self.client.post(
            f"/dashboard/games/{self.owner_game_id}/terminal",
            data={"csrf_token": "terminal-test-csrf-token"},
        )
        self.assertEqual(anonymous.status_code, 400)
        anonymous.close()

        missing_csrf = self._authenticated(self.owner_id).post(
            f"/dashboard/games/{self.owner_game_id}/terminal",
            data={},
        )
        self.assertEqual(missing_csrf.status_code, 400)
        missing_csrf.close()

        invalid_csrf = self._authenticated(self.owner_id).post(
            f"/dashboard/games/{self.owner_game_id}/terminal",
            data={"csrf_token": "wrong-token"},
        )
        self.assertEqual(invalid_csrf.status_code, 400)
        invalid_csrf.close()

        from app.db import execute, fetchone, get_db

        with get_db() as db:
            execute(
                db,
                "UPDATE users SET status='suspended' WHERE id=?",
                (self.owner_id,),
            )
        inactive = self._launch(self._authenticated(self.owner_id), self.owner_game_id)
        self.assertEqual(inactive.status_code, 302)
        self.assertIn("/login", inactive.headers["Location"])
        inactive.close()

        with get_db() as db:
            execute(
                db,
                "UPDATE users SET status='active', email_verified_at=NULL WHERE id=?",
                (self.owner_id,),
            )
        unverified = self._launch(self._authenticated(self.owner_id), self.owner_game_id)
        self.assertEqual(unverified.status_code, 302)
        self.assertIn("/login", unverified.headers["Location"])
        unverified.close()

        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sandbox_runs"))

    def test_game_edit_button_exists_only_while_gate_is_enabled(self):
        client = self._authenticated(self.owner_id)
        enabled = client.get(f"/dashboard/games/{self.owner_game_id}/edit")
        self.assertIn(b"Open staging terminal", enabled.data)
        enabled.close()
        from app import config
        with mock.patch.object(config, "TERMINAL_LAUNCH_ENABLED", False):
            disabled = client.get(f"/dashboard/games/{self.owner_game_id}/edit")
        self.assertNotIn(b"Open staging terminal", disabled.data)
        disabled.close()


if __name__ == "__main__":
    unittest.main()
