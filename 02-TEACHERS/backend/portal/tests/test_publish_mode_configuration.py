"""Publishing policy must survive operator spelling/whitespace, or fail closed."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PublishModeConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cbg-publish-mode-")
        self.addCleanup(self.tmp.cleanup)

    def run_python(self, code, mode=None):
        root = Path(self.tmp.name)
        environment = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        environment.update({
            "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
            "CBG_SKIP_DOTENV": "1", "CBG_DEV": "1",
            "CBG_ENVIRONMENT": "production",
            "SECRET_KEY": "publish-mode-local-synthetic-key-2026!",
            "PUBLIC_BASE_URL": "http://localhost", "PORTAL_ORIGIN": "http://localhost",
            "BASE_PATH": "", "SESSION_COOKIE_SECURE": "0", "MAIL_ENABLED": "0",
            "STORAGE_ROOT": str(root / "storage"),
            "DATABASE_PATH": str(root / "portal.sqlite3"), "DATABASE_URL": "",
            "TERMINAL_LAUNCH_ENABLED": "0", "TERMINAL_ORIGIN": "",
        })
        if mode is not None:
            environment["PUBLISH_MODE"] = mode
        return subprocess.run(
            [sys.executable, "-B", "-c", textwrap.dedent(code)],
            cwd=ROOT, env=environment, text=True, capture_output=True,
            timeout=30, check=False,
        )

    def test_known_modes_and_existing_default_are_normalized(self):
        for supplied, expected in (
            (None, "immediate"), ("immediate", "immediate"),
            ("instant", "immediate"), (" IMMEDIATE ", "immediate"),
            (" Instant ", "immediate"), ("review", "review"),
            (" Review ", "review"), ("REVIEW", "review"),
        ):
            with self.subTest(mode=supplied):
                completed = self.run_python(
                    "from app import config; print(config.PUBLISH_MODE)", supplied,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertEqual(completed.stdout.strip(), expected)

    def test_unknown_or_empty_policy_refuses_startup_before_storage_creation(self):
        for supplied in ("", "   ", "reviev", "moderated", "false", "review,immediate"):
            with self.subTest(mode=supplied):
                completed = self.run_python("from app import create_app; create_app()", supplied)
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn("PUBLISH_MODE", completed.stderr)
                self.assertFalse((Path(self.tmp.name) / "storage").exists())
                self.assertFalse((Path(self.tmp.name) / "portal.sqlite3").exists())

    def test_normalized_review_mode_controls_real_publication_and_versions(self):
        completed = self.run_python('''
            import json
            from app import create_app
            from app.db import get_db
            from app.services.security import hash_password, iso

            app = create_app()
            password = "SyntheticFixture!2026"
            with get_db() as db:
                for name, role in (("creator", "teacher"), ("reviewer", "moderator")):
                    db.execute("""INSERT INTO users
                        (username,email,password_hash,display_name,role,status,
                         email_verified_at,auth_version,created_at,updated_at)
                        VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                        (name, name + "@example.invalid", hash_password(password),
                         name, role, iso(), iso(), iso()))
                licence = db.execute("SELECT id FROM licences WHERE slug='cc-by-4'").fetchone()[0]

            def post(client, path, data):
                client.get("/login")
                with client.session_transaction() as session:
                    csrf = session["_csrf"]
                response = client.post(path, data={**data, "csrf_token": csrf})
                assert response.status_code == 302, (path, response.status_code)

            owner, staff, anonymous = (app.test_client() for _ in range(3))
            for client, name in ((owner, "creator"), (staff, "reviewer")):
                post(client, "/login", {"login": name, "password": password})
            html = "<!doctype html><html><body><button>Play</button></body></html>"
            form = {"title": "Review configuration fixture", "licence_id": str(licence),
                    "ownership_attested": "1", "ingest_path": "paste", "html": html}
            post(owner, "/dashboard/games/new", {**form, "action": "publish"})
            with get_db() as db:
                game = dict(db.execute("SELECT * FROM games").fetchone())
            path = f"/dashboard/games/{game['id']}/edit"
            statuses = []

            def verify(expected):
                with get_db() as db:
                    status = db.execute("SELECT status FROM games WHERE id=?", (game["id"],)).fetchone()[0]
                assert status == expected, (status, expected)
                # The code view needs a free account (6 Nov 2026): a visitor is sent to sign in.
                for public_path, shown in ((f"/play-frame/{game['slug']}", 200), (f"/games/{game['slug']}/source", 302)):
                    response = anonymous.get(public_path)
                    assert response.status_code == (shown if expected == "published" else 404), (public_path, response.status_code)
                statuses.append(status)

            def approve():
                post(staff, f"/admin/games/{game['id']}/status", {"status": "published"})
                verify("published")

            verify("pending_review")
            approve()
            post(owner, path, {**form, "action": "replace_code", "html": html + "<!--v2-->"})
            verify("pending_review")
            approve()
            post(owner, path, {**form, "action": "rollback", "version_number": "1"})
            verify("pending_review")
            approve()
            print(json.dumps(statuses))
        ''', " Review ")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout), ["pending_review", "published"] * 3)


if __name__ == "__main__":
    unittest.main()
