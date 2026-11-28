import os
import tempfile
import unittest
from unittest.mock import patch

from tests.test_security_gauntlet_w2d_authz import _fresh_env


class OperationalRoutesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        _fresh_env(self.enterContext(tempfile.TemporaryDirectory()))
        from app.db import execute, fetchone, get_db
        from app.factory import create_app
        from app.services.auth_service import insert_session_row
        from app.services.security import hash_password, iso

        self.app = create_app()
        self.app.testing = True
        self.client = self.app.test_client()
        now = iso()
        with get_db() as db:
            licence = fetchone(db, "SELECT id FROM licences WHERE is_default = 1")
            reporter = execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                ("reporter", "reporter@example.test", hash_password("Test-password-7!"),
                 "Reporter", "teacher", "active", now, 1, now, now),
            ).lastrowid
            admin = execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                ("admin_v32", "admin@example.test", hash_password("Test-password-8!"),
                 "Admin", "admin", "active", now, 1, now, now),
            ).lastrowid
            game = execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,summary,status,licence_id,
                   ingest_path,ownership_attested,published_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("reportable-v32", "reportable-game", reporter, "Reportable Game", "Test",
                 "published", licence["id"], "paste", 1, now, now, now),
            ).lastrowid
        self.reporter_id = reporter
        self.admin_id = admin
        self.game_id = game
        with get_db() as db:
            self._sids = {
                reporter: insert_session_row(db, reporter),
                admin: insert_session_row(db, admin),
            }

    def _session_as(self, user_id):
        with self.client.session_transaction() as session:
            session.clear()
            session["uid"] = int(user_id)
            session["auth_v"] = 1
            session["sid"] = self._sids[user_id]
            session["_csrf"] = "v32-csrf"

    def test_policy_pages_are_public(self):
        for path in ("/terms", "/privacy", "/community-guidelines"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)

    def test_report_submission_deduplicates_and_admin_resolves(self):
        from app.db import fetchone, get_db

        self._session_as(self.reporter_id)
        payload = {
            "csrf_token": "v32-csrf",
            "reason": "privacy",
            "details": "The game asks learners to enter identifying information.",
        }
        first = self.client.post("/games/reportable-game/report", data=payload)
        self.assertEqual(first.status_code, 302)
        second = self.client.post("/games/reportable-game/report", data=payload)
        self.assertEqual(second.status_code, 302)
        with get_db() as db:
            count = fetchone(db, "SELECT COUNT(*) AS c FROM reports WHERE game_id = ?", (self.game_id,))["c"]
            report = fetchone(db, "SELECT id,status FROM reports WHERE game_id = ?", (self.game_id,))
        self.assertEqual(count, 1)
        self.assertEqual(report["status"], "open")

        self._session_as(self.admin_id)
        resolved = self.client.post(
            f"/admin/reports/{report['id']}/status",
            data={"csrf_token": "v32-csrf", "status": "resolved"},
        )
        self.assertEqual(resolved.status_code, 302)
        with get_db() as db:
            updated = fetchone(db, "SELECT status,resolved_by,resolved_at FROM reports WHERE id = ?", (report["id"],))
        self.assertEqual(updated["status"], "resolved")
        self.assertEqual(updated["resolved_by"], self.admin_id)
        self.assertTrue(updated["resolved_at"])

    def test_suite_reports_the_traceback_under_an_unexpected_server_response(self):
        from io import StringIO
        import logging

        from scripts.run_security_tests import ServerTracebackResult

        class BadResponse(unittest.TestCase):
            def runTest(self):
                try:
                    raise RuntimeError("synthetic server exception")
                except RuntimeError:
                    logging.getLogger("app.factory").exception("Request failed")
                self.assertEqual(500, 302)

        output = StringIO()
        with patch.object(logging.getLogger("app.factory"), "propagate", False):
            result = unittest.TextTestRunner(stream=output, resultclass=ServerTracebackResult).run(BadResponse())
        self.assertEqual(len(result.failures), 1)
        self.assertIn("Server traceback for ", output.getvalue())
        self.assertIn("RuntimeError: synthetic server exception", output.getvalue())


if __name__ == "__main__":
    unittest.main()
