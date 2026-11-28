"""Account privacy regressions using isolated users, storage and mocked SMTP."""
from __future__ import annotations

import hashlib
import json
import smtplib
import unittest
from unittest import mock


LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
TEST_PASSWORD = "PrivacyFixture!42Password"


class AuthenticationPrivacyTests(unittest.TestCase):
    def setUp(self):
        # Import locally so discovery does not include the helper's test cases.
        from tests.test_security_remediation import SecurityRemediationTests
        self.fx = SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        register_limit = mock.patch.object(self.fx.config, "RATE_REGISTER_PER_IP", 200)
        register_limit.start()
        self.addCleanup(register_limit.stop)

    def _registration(self, username, email, *, locale="en"):
        client = self.fx.app.test_client()
        with self.fx.post(client, "/register?lang=" + locale, {
            "username": username, "email": email,
            "password": TEST_PASSWORD, "password2": TEST_PASSWORD, "accept": "1",
        }) as response:
            public = (response.status_code, response.headers.get("Location"), response.get_data())
        with client.session_transaction() as state:
            flashes = list(state.get("_flashes", []))
        return public, flashes

    def _rows(self):
        from app.db import fetchall
        # Digest private fixture rows so a failure never prints password hashes.
        result = {}
        with self.fx.db() as db:
            for table in ("users", "auth_tokens", "audit_events", "sessions"):
                rows = [dict(row) for row in fetchall(db, f"SELECT * FROM {table} ORDER BY id")]
                result[table] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        return result

    def test_registration_success_duplicate_and_smtp_failure_share_public_response_in_all_locales(self):
        from app.i18n import t
        from app.services import auth_service
        for locale in LOCALES:
            with self.subTest(locale=locale):
                suffix = locale.replace("-", "_")
                username, email = "created_" + suffix, "created_" + suffix + "@example.invalid"
                with mock.patch.object(auth_service, "mail_is_configured", return_value=True):
                    with mock.patch.object(auth_service.mailer, "verification_email", return_value={"ok": True}) as deliver:
                        created = self._registration(username, email, locale=locale)
                        duplicate_user = self._registration(username, "other_" + suffix + "@example.invalid", locale=locale)
                        duplicate_email = self._registration("other_" + suffix, email, locale=locale)
                    self.assertEqual(deliver.call_count, 1, "Duplicates must not send verification mail")
                    before_failure = self._rows()
                    with mock.patch.object(auth_service.mailer, "verification_email", return_value={
                        "ok": False, "error": "PRIVATE_SYNTHETIC_SMTP_EXCEPTION",
                    }):
                        failed = self._registration("failed_" + suffix, "failed_" + suffix + "@example.invalid", locale=locale)
                self.assertEqual(created[0][0], 302)
                self.assertEqual(created, duplicate_user)
                self.assertEqual(created, duplicate_email)
                self.assertEqual(created, failed)
                self.assertEqual(created[1], [("success", t("auth.flash.registerGeneric", _locale=locale))])
                self.assertEqual(self._rows(), before_failure, "Failed delivery must preserve all prior auth rows")
                self.assertNotIn(b"PRIVATE_SYNTHETIC_SMTP_EXCEPTION", failed[0][2])

    def test_failed_delivery_removes_new_tokens_audit_and_sessions_only(self):
        from app.services import auth_service
        before = self._rows()
        created_ids = []

        def fail_delivery(_email, username, _link, **_options):
            with self.fx.db() as db:
                user = self.fx.fetchone(db, "SELECT id FROM users WHERE username=?", (username,))
                self.assertIsNotNone(user)
                created_ids.append(user["id"])
                self.assertEqual(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM auth_tokens WHERE user_id=?", (user["id"],))["n"], 1)
                self.assertEqual(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM audit_events WHERE actor_id=?", (user["id"],))["n"], 1)
                auth_service.insert_session_row(db, user["id"])
            return {"ok": False, "error": "PRIVATE_SYNTHETIC_DELIVERY_DETAIL"}

        with mock.patch.object(auth_service, "mail_is_configured", return_value=True):
            with mock.patch.object(auth_service.mailer, "verification_email", side_effect=fail_delivery):
                public, flashes = self._registration("rollback_teacher", "rollback@example.invalid")
        self.assertEqual(public[0], 302)
        self.assertEqual(len(created_ids), 1)
        self.assertEqual(self._rows(), before)
        self.assertNotIn(b"PRIVATE_SYNTHETIC_DELIVERY_DETAIL", public[2])
        self.assertTrue(flashes)

    def test_missing_mail_configuration_does_not_lookup_account_identity(self):
        from app.services import auth_service
        from app.i18n import t
        before = self._rows()
        with mock.patch.object(auth_service, "mail_is_configured", return_value=False):
            with mock.patch.object(auth_service, "fetchone", side_effect=AssertionError("Must not query account identity")):
                existing = self._registration("creator", "creator@example.invalid")
                missing = self._registration("mail_disabled", "mail_disabled@example.invalid")
        for public, flashes in (existing, missing):
            self.assertEqual(public[0], 200)
            self.assertIsNone(public[1])
            self.assertIn(t("auth.error.mailNotConfigured").encode(), public[2])
            self.assertEqual(flashes, [])
        self.assertEqual(self._rows(), before)

    def test_duplicate_insert_race_keeps_generic_result_and_existing_credentials(self):
        from app.services import auth_service
        from app.i18n import t
        before = self._rows()
        with self.fx.app.test_request_context("/register"):
            with mock.patch.object(auth_service, "mail_is_configured", return_value=True):
                # Let the actual unique constraint catch an existing username
                # after the prechecks miss it, as with a concurrent registration.
                with mock.patch.object(auth_service, "fetchone", return_value=None):
                    with mock.patch.object(auth_service.mailer, "verification_email") as deliver:
                        result = auth_service.register_user(
                            "creator", "race@example.invalid", TEST_PASSWORD, terms_accepted=True,
                        )
        self.assertEqual(result, {"ok": True, "message": t("auth.flash.registerGeneric")})
        deliver.assert_not_called()
        self.assertEqual(self._rows(), before)

    def test_duplicate_and_new_registration_each_do_one_current_password_hash(self):
        from app.services import auth_service
        with mock.patch.object(auth_service, "mail_is_configured", return_value=True):
            with mock.patch.object(auth_service.mailer, "verification_email", return_value={"ok": True}):
                with mock.patch.object(auth_service, "hash_password", wraps=auth_service.hash_password) as hashes:
                    self._registration("creator", "different@example.invalid")
                    self._registration("new_hash_teacher", "new_hash@example.invalid")
        self.assertEqual(hashes.call_count, 2)
        self.assertTrue(all(call.args == (TEST_PASSWORD,) for call in hashes.call_args_list))

    def test_first_missing_and_existing_wrong_password_each_verify_one_hash(self):
        from app.services import auth_service
        from app.i18n import t
        dummy = auth_service._MISSING_USER_PASSWORD_HASH
        self.assertIsInstance(dummy, str, "The timing pad must exist before the first missing login")
        with self.fx.db() as db:
            known = self.fx.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (self.fx.ids["creator"],))["password_hash"]
        self.assertEqual(dummy.split("$", 1)[0], known.split("$", 1)[0])
        before = self._rows()
        with mock.patch.object(auth_service, "hash_password", side_effect=AssertionError("No lazy first-login hash generation")):
            with mock.patch.object(auth_service, "verify_password", wraps=auth_service.verify_password) as verify:
                for login in ("missing_teacher", "creator"):
                    client = self.fx.app.test_client()
                    with self.fx.post(client, "/login", {"login": login, "password": "WrongFixture!42Password"}) as response:
                        self.assertEqual(response.status_code, 200)
                        self.assertIn(t("auth.error.incorrectCredentials").encode(), response.data)
                    with client.session_transaction() as state:
                        self.assertNotIn("uid", state)
                        self.assertNotIn("sid", state)
        self.assertEqual(verify.call_count, 2)
        self.assertTrue(verify.call_args_list[0].args[0] == dummy)
        self.assertTrue(verify.call_args_list[1].args[0] == known)
        self.assertEqual(self._rows(), before)

    def test_dummy_verification_match_cannot_authenticate_missing_account(self):
        from app.services import auth_service
        before = self._rows()
        client = self.fx.app.test_client()
        with mock.patch.object(auth_service, "verify_password", return_value=True):
            with self.fx.post(client, "/login", {"login": "missing_match", "password": TEST_PASSWORD}) as response:
                self.assertEqual(response.status_code, 200)
        with client.session_transaction() as state:
            self.assertNotIn("uid", state)
            self.assertNotIn("sid", state)
        self.assertEqual(self._rows(), before)

    def test_legacy_hash_still_verifies_without_replacing_account_hash(self):
        from werkzeug.security import generate_password_hash
        from app.services import auth_service
        legacy = generate_password_hash("LegacyFixture!42Password", method="pbkdf2:sha256:100000")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE users SET password_hash=? WHERE id=?", (legacy, self.fx.ids["creator"]))
        with mock.patch.object(auth_service, "verify_password", wraps=auth_service.verify_password) as verify:
            with self.fx.post(self.fx.app.test_client(), "/login", {
                "login": "creator", "password": "WrongFixture!42Password",
            }) as wrong:
                self.assertEqual(wrong.status_code, 200)
            with self.fx.post(self.fx.app.test_client(), "/login", {
                "login": "creator", "password": "LegacyFixture!42Password",
            }) as correct:
                self.assertEqual(correct.status_code, 302)
        self.assertEqual(verify.call_count, 2)
        self.assertTrue(all(call.args[0] == legacy for call in verify.call_args_list))
        with self.fx.db() as db:
            stored = self.fx.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (self.fx.ids["creator"],))["password_hash"]
        self.assertTrue(stored == legacy, "Timing mitigation must not rewrite existing credentials")

    def test_actual_smtp_exception_stays_redacted_in_public_response_and_private_log(self):
        from app.services import auth_service
        secret = "PRIVATE_SYNTHETIC_SMTP_DETAIL token=FixtureToken42"
        with mock.patch.object(self.fx.config, "mail_ready", return_value=True):
            with mock.patch.object(self.fx.config, "SMTP_FROM", "mail@example.invalid"):
                with mock.patch.object(self.fx.config, "SMTP_USE_SSL", False):
                    with mock.patch.object(self.fx.config, "SMTP_PORT", 587):
                        with mock.patch.object(auth_service.mailer.smtplib, "SMTP", side_effect=smtplib.SMTPException(secret)):
                            public, flashes = self._registration("log_redaction", "redaction@example.invalid")
        self.assertEqual(public[0], 302)
        self.assertTrue(flashes)
        log = (self.fx.config.STORAGE / "logs/mail.log").read_text()
        self.assertIn("STATUS: failed", log)
        self.assertIn("TO: [REDACTED]", log)
        self.assertIn("REASON: SMTPException", log)
        for value in (secret, "redaction@example.invalid", "FixtureToken42"):
            self.assertNotIn(value, log)
            self.assertNotIn(value.encode(), public[2])

    def test_malformed_hash_fails_safely_without_replacement(self):
        from app.i18n import t
        stored_cases = (
            "sha256$abc$" + ("ab" * 32),
            "pbkdf2:sha256:nope$abc$" + ("ab" * 32),
            "not-a-kdf$abc$" + ("cd" * 32),
        )
        for stored in stored_cases:
            with self.subTest(method=stored.split("$", 1)[0]):
                with self.fx.db() as db:
                    self.fx.execute(
                        db, "UPDATE users SET password_hash=? WHERE id=?",
                        (stored, self.fx.ids["creator"]),
                    )
                client = self.fx.app.test_client()
                with self.fx.post(client, "/login", {
                    "login": "creator", "password": "WrongFixture!42Password",
                }) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(t("auth.error.incorrectCredentials").encode(), response.data)
                    self.assertNotIn(b"Traceback", response.data)
                    self.assertNotIn(b"ValueError", response.data)
                with client.session_transaction() as state:
                    self.assertNotIn("uid", state)
                    self.assertNotIn("sid", state)
                with self.fx.db() as db:
                    current = self.fx.fetchone(
                        db, "SELECT password_hash FROM users WHERE id=?",
                        (self.fx.ids["creator"],),
                    )["password_hash"]
                self.assertEqual(current, stored)

    def test_malformed_hash_password_change_preserves_existing_auth_state(self):
        from app.i18n import t
        from app.services.security import expires_in, hash_token, iso

        stored = "pbkdf2:sha256:nope$abc$" + ("ab" * 32)
        user_id = self.fx.ids["creator"]
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE users SET password_hash=? WHERE id=?", (stored, user_id))
            self.fx.execute(db, """INSERT INTO auth_tokens
                (user_id,purpose,token_hash,expires_at,created_at)
                VALUES (?,?,?,?,?)""",
                (user_id, "password_reset", hash_token("SyntheticResetFixture42"), expires_in(1), iso()))
            self.assertGreater(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM sessions WHERE user_id=?",
                                               (user_id,))["n"], 0)
            self.assertEqual(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM auth_tokens WHERE user_id=?",
                                             (user_id,))["n"], 1)
        before = self._rows()
        with self.fx.post(self.fx.owner, "/settings/security", {
            "current_password": "LocalFixture!42Password",
            "password": TEST_PASSWORD, "password2": TEST_PASSWORD,
        }) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(t("auth.error.currentPasswordIncorrect").encode(), response.data)
            self.assertNotIn(b"ValueError", response.data)
        self.assertEqual(self._rows(), before,
                         "A failed change must preserve credentials, auth versions, sessions, reset tokens and audit rows")
        self.assertEqual(self.fx.owner.get("/dashboard").status_code, 200)


if __name__ == "__main__":
    unittest.main()
