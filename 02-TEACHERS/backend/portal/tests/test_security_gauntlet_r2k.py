"""WAVE-2 LOOP-2 Lane K: mutation contracts for lying round-1 w2 tests.

CBG-SEC-118..122. These assertions must go red when the named protection is
deleted or when a round-1 test is rolled back to its vacuous oracle
(ZIP64-or-valid-ZIP, fixture==deployable without a reviewed pin, config-only
cookie name, product player_surface_kind as CSRF skip list, 302-as-CSRF).
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-r2k-secret-key-32c")

from app.services.game_validate import (  # noqa: E402
    _zip_directory_preflight,
    extract_zip_to,
    validate_zip_bytes,
)
from tests.test_security_gauntlet_w2a_archive import (  # noqa: E402
    HTML,
    _inject_zip64_records,
    _zip_bytes,
)
from tests.test_security_gauntlet_w2i_worker import (  # noqa: E402
    REVIEWED_PLAYER_WORKER_SHA256,
    assert_reviewed_worker_pair,
)


W2A = ROOT / "tests/test_security_gauntlet_w2a_archive.py"
W2C = ROOT / "tests/test_security_gauntlet_w2c_player.py"
W2E = ROOT / "tests/test_security_gauntlet_w2e_session.py"
W2K = ROOT / "tests/test_security_gauntlet_w2k_suite.py"
W2L = ROOT / "tests/test_security_gauntlet_w2l_invariants.py"
W2_ROUND2 = ROOT / "tests/test_security_gauntlet_w2_round2.py"
FIXTURE_WORKER = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare/player-worker.js"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r2k.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-r2k-secret-key-32c",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "0",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "RATE_WINDOW_SECONDS": "900",
        "RATE_LOGIN_PER_IP": "100",
        "RATE_REGISTER_PER_IP": "100",
        "RATE_RESET_PER_IP": "100",
        "RATE_RESEND_PER_IP": "100",
        "RESEND_COOLDOWN_SECONDS": "0",
        "TRUST_PROXY": "0",
        "CBG_SKIP_DOTENV": "1",
        "TERMINAL_LAUNCH_ENABLED": "0",
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


class CbgSec118Zip64PreflightTests(unittest.TestCase):
    """ZIP64 locator/EOCD overlay must be rejected as ZIP64, not generic gap."""

    def test_zip64_gap_inject_is_named_zip64_before_extract(self):
        honest = _zip_bytes([("index.html", HTML), ("game.js", b"window.ok=1")])
        injected = _inject_zip64_records(honest)
        preflight = _zip_directory_preflight(injected)
        self.assertIsNotNone(preflight)
        self.assertIn("ZIP64", preflight)
        self.assertNotIn("valid ZIP", preflight or "")
        result = validate_zip_bytes(injected)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("ZIP64" in item for item in result["errors"]), result)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                extract_zip_to(injected, Path(tmp) / "out")
            dest = Path(tmp) / "out"
            self.assertFalse(dest.exists() and any(dest.rglob("*")))

    def test_w2a_zip64_tests_do_not_accept_generic_gap_message(self):
        source = W2A.read_text(encoding="utf-8")
        self.assertNotIn(
            '"ZIP64" in preflight or "valid ZIP" in preflight',
            source,
        )
        self.assertIn('self.assertIn("ZIP64", preflight)', source)


class CbgSec119WorkerReviewedPinTests(unittest.TestCase):
    """Fixture==deployable without a reviewed digest is the CBG-SEC-003 lie."""

    def test_both_copies_match_the_reviewed_pin_and_are_distinct(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )

    def test_joint_drift_off_the_pin_is_rejected_even_when_hashes_match(self):
        drifted = DEPLOYABLE_WORKER.read_bytes() + b"\n// r2k-joint-drift\n"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(drifted)
            deployable.write_bytes(drifted)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            self.assertIn("fixture digest", str(raised.exception))

    def test_w2_worker_tests_pin_the_reviewed_digest_not_equality_alone(self):
        for path in (W2K, W2L, W2C):
            source = path.read_text(encoding="utf-8")
            self.assertIn(
                "REVIEWED_PLAYER_WORKER_SHA256",
                source,
                f"{path.name} must pin the reviewed Worker digest",
            )


class CbgSec120HostCookieSetCookieTests(unittest.TestCase):
    """Production __Host- must be asserted from Set-Cookie, not config."""

    def test_production_set_cookie_uses_host_prefix(self):
        env = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        with tempfile.TemporaryDirectory() as tmp:
            env.update({
                "PYTHONPATH": str(ROOT),
                "CBG_SKIP_DOTENV": "1",
                "CBG_DEV": "0",
                "CBG_ENVIRONMENT": "production",
                "SECRET_KEY": "production-r2k-secret-key-32chars!",
                "PUBLIC_BASE_URL": "https://portal.classboardgames.com",
                "PORTAL_ORIGIN": "https://portal.classboardgames.com",
                "SESSION_COOKIE_SECURE": "1",
                "BASE_PATH": "",
                "STORAGE_ROOT": tmp,
                "DATABASE_PATH": str(Path(tmp) / "portal.sqlite3"),
                "DATABASE_URL": "",
                "MAX_GAME_PACKAGE_BYTES": "52428800",
            })
            completed = subprocess.run(
                [
                    sys.executable, "-B", "-c",
                    "from app import create_app, config; "
                    "app=create_app(); "
                    "print(app.config['SESSION_COOKIE_NAME']); "
                    "r=app.test_client().get('/login', base_url=config.PUBLIC_BASE_URL); "
                    "print(r.headers.get('Set-Cookie',''))",
                ],
                cwd=str(ROOT),
                env=env,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(lines), 2, completed.stdout)
        self.assertEqual(lines[0], "__Host-cbg_portal_session")
        cookie = lines[1]
        self.assertTrue(cookie.startswith("__Host-cbg_portal_session="), cookie)
        for attribute in ("Secure", "HttpOnly", "Path=/"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain=", cookie)

    def test_w2l_i27_reads_set_cookie_not_config_alone(self):
        source = W2L.read_text(encoding="utf-8")
        block = source.split(
            "def test_i27_staging_and_production_host_cookie_names", 1
        )[1].split("def test_i29_", 1)[0]
        self.assertIn("create_app()", block)
        self.assertIn("Set-Cookie", block)
        self.assertIn("__Host-cbg_portal_session=", block)


class CbgSec121CsrfEveryRouteOracleTests(unittest.TestCase):
    """Every-route CSRF must not skip dashboard via product player_surface_kind."""

    def test_every_route_helper_does_not_import_player_surface_kind(self):
        source = W2E.read_text(encoding="utf-8")
        helper = source.split("def _portal_mutating_rules", 1)[1].split(
            "def test_every_state_changing_route", 1
        )[0]
        self.assertNotIn("player_surface_kind(", helper)
        self.assertNotIn("import player_surface_kind", helper)
        self.assertIn("PLAYER_PREFIXES", helper)
        self.assertIn("POST /dashboard/games/new", source)
        self.assertIn("POST /admin/games/1/status", source)

    def test_dashboard_and_admin_mutations_are_400_without_csrf(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        _fresh_env(self._tmp.name)
        from app import create_app

        app = create_app()
        client = app.test_client()
        for path in (
            "/dashboard/games/new",
            "/dashboard/games/1/remix-from",
            "/admin/games/1/status",
        ):
            with self.subTest(path=path):
                response = client.post(path, data={"title": "x", "status": "published"})
                self.assertEqual(response.status_code, 400, path)
                response.close()


class CbgSec122AdminCsrfNotLoginRedirectTests(unittest.TestCase):
    """Admin CSRF failure must be 400, not 302-to-login."""

    def test_admin_status_without_csrf_is_400(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        _fresh_env(self._tmp.name)
        from app import create_app

        response = create_app().test_client().post(
            "/admin/games/1/status", data={"status": "published"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertNotEqual(response.status_code, 302)
        response.close()

    def test_round2_admin_csrf_test_no_longer_allows_302(self):
        source = W2_ROUND2.read_text(encoding="utf-8")
        block = source.split(
            "def test_admin_game_status_without_csrf", 1
        )[1].split("if __name__", 1)[0]
        self.assertIn("status_code, 400", block)
        self.assertNotIn("(302, 400)", block)


class CbgSecPlayableEntryJailLockTests(unittest.TestCase):
    """Round-1 playable_entry jail is honest; lock the original LFI payloads."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app, config
        from tests.test_security_gauntlet_w2f_storage import _PortalHarness

        class Harness(_PortalHarness, unittest.TestCase):
            pass

        self.harness = Harness()
        self.app = create_app()
        self.client = self.app.test_client()
        self.harness.app = self.app
        self.harness.client = self.client
        self.storage = Path(config.STORAGE).resolve()
        self.harness._create_user("alice")
        self.harness._login("alice")
        self.game = self.harness._publish_html(self.client, "R2K Jail Target")
        self.slug = self.game["slug"]
        self.secret = self.storage / "games" / "SECRET_SHOULD_NOT_LEAK.txt"
        self.secret.write_text("TOPSECRET", encoding="utf-8")
        self.outside = Path(self._tmp.name).resolve().parent / "r2k-outside-secret.txt"
        self.outside.write_text("OUTSIDE", encoding="utf-8")

    def tearDown(self):
        try:
            self.outside.unlink()
        except FileNotFoundError:
            pass
        self._tmp.cleanup()

    def test_playable_entry_lfi_payloads_are_404_and_do_not_leak(self):
        from app.db import execute, get_db

        payloads = (
            "/etc/passwd",
            str(self.outside),
            "../../SECRET_SHOULD_NOT_LEAK.txt",
            str(self.secret),
        )
        for value in payloads:
            with self.subTest(playable_entry=value):
                with get_db() as db:
                    execute(
                        db,
                        "UPDATE game_versions SET playable_entry = ? WHERE game_id = ?",
                        (value, self.game["id"]),
                    )
                response = self.client.get(f"/play-frame/{self.slug}")
                self.assertEqual(response.status_code, 404, response.data[:160])
                self.assertNotIn(b"TOPSECRET", response.data)
                self.assertNotIn(b"OUTSIDE", response.data)
                self.assertNotIn(b"User Database", response.data)
                self.assertNotIn(b"root:", response.data)
                response.close()


if __name__ == "__main__":
    unittest.main()
