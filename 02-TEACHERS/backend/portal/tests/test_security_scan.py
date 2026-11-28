from pathlib import Path
import unittest

from scripts.security_scan import (
    FORBIDDEN_SUFFIXES,
    SECRET_PATTERNS,
    contains_sensitive_assignment,
    secret_scan_exempt,
)


class SecurityScanTests(unittest.TestCase):
    def test_tests_are_not_blanket_exempt_from_secret_scanning(self):
        self.assertFalse(secret_scan_exempt(Path("tests/test_terminal_integration.py")))
        self.assertFalse(secret_scan_exempt(Path("tests/terminal-contract.test.mjs")))
        self.assertFalse(secret_scan_exempt(Path("tests/test_html_validation_v32.py")))
        self.assertFalse(secret_scan_exempt(Path("scripts/security_scan.py"), "github_token"))
        self.assertFalse(
            secret_scan_exempt(Path("app/services/game_validate.py"), "github_token")
        )

    def test_token_signature_is_detected_without_storing_a_token_fixture(self):
        candidate = "CLOUDFLARE_API_TOKEN=" + ("A" * 24)
        self.assertIsNotNone(SECRET_PATTERNS["cloudflare_token"].search(candidate))

    def test_quoted_cloudflare_and_github_service_tokens_are_detected(self):
        quoted = 'CLOUDFLARE_API_TOKEN="' + ("A" * 24) + '"'
        service = "ghs_" + ("A" * 36)
        self.assertIsNotNone(SECRET_PATTERNS["cloudflare_token"].search(quoted))
        self.assertIsNotNone(SECRET_PATTERNS["github_token"].search(service))

    def test_force_tracked_private_key_suffix_is_forbidden(self):
        self.assertIn(".key", FORBIDDEN_SUFFIXES)

    def test_portal_secret_assignments_and_database_credentials_are_detected(self):
        flask_assignment = "SECRET" + "_KEY=" + ("A" * 32)
        database_assignment = (
            "DATABASE" + "_URL=mysql+pymysql://portal:" + ("B" * 24) + "@db/portal"
        )
        self.assertTrue(contains_sensitive_assignment(flask_assignment))
        self.assertTrue(contains_sensitive_assignment(database_assignment))
        self.assertFalse(contains_sensitive_assignment("SECRET" + "_KEY="))
        self.assertFalse(
            contains_sensitive_assignment("SECRET" + "_KEY=<generated-staging-secret>")
        )


if __name__ == "__main__":
    unittest.main()
