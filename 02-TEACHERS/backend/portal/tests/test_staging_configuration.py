from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STAGING_PORTAL = "https://portal-staging.classboardgames.com"
STAGING_TERMINAL = "https://classboard-terminal-worker-staging.joeupandup.workers.dev"
PRODUCTION_TERMINAL = "https://terminal.classboardgames.com"
TEST_FLASK_SECRET = "test-only-flask-secret-is-not-a-launch-key"
TEST_LAUNCH_SECRET = "test-only-launch-signing-key-is-separate-000000"


class StagingConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **overrides):
        clean = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        clean.update(
            {
                "PYTHONPATH": str(ROOT),
                "PYTHONPYCACHEPREFIX": str(Path(self.tmp.name) / "pycache"),
                "CBG_SKIP_DOTENV": "1",
                "CBG_DEV": "0",
                "CBG_ENVIRONMENT": "staging",
                "SECRET_KEY": TEST_FLASK_SECRET,
                "PUBLIC_BASE_URL": STAGING_PORTAL,
                "PORTAL_ORIGIN": STAGING_PORTAL,
                "PORTAL_RELEASE": "60742522-staging-test",
                "TERMINAL_ORIGIN": STAGING_TERMINAL,
                "TERMINAL_LAUNCH_ENABLED": "0",
                "SESSION_COOKIE_SECURE": "1",
                "BASE_PATH": "",
                "STORAGE_ROOT": str(Path(self.tmp.name) / "storage"),
                "DATABASE_PATH": str(Path(self.tmp.name) / "portal.sqlite3"),
                "DATABASE_URL": "",
                "MAX_GAME_PACKAGE_BYTES": "52428800",
            }
        )
        for name, value in overrides.items():
            if value is None:
                clean.pop(name, None)
            else:
                clean[name] = value
        return clean

    def run_python(self, code, **overrides):
        return subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=ROOT,
            env=self.env(**overrides),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )

    def test_valid_staging_configuration_is_exact_and_launch_defaults_off(self):
        completed = self.run_python(
            "import json; from app import config; "
            "print(json.dumps({'environment': config.CBG_ENVIRONMENT, "
            "'portal': config.PORTAL_ORIGIN, 'terminal': config.TERMINAL_ORIGIN, "
            "'cookie': config.SESSION_COOKIE_NAME, 'enabled': config.TERMINAL_LAUNCH_ENABLED, "
            "'limit': config.MAX_GAME_PACKAGE_BYTES}))"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertEqual(value["environment"], "staging")
        self.assertEqual(value["portal"], STAGING_PORTAL)
        self.assertEqual(value["terminal"], STAGING_TERMINAL)
        self.assertEqual(value["cookie"], "__Host-cbg_portal_staging")
        self.assertFalse(value["enabled"])
        self.assertEqual(value["limit"], 50 * 1024 * 1024)

    def test_missing_and_malformed_staging_values_fail_closed(self):
        cases = (
            {"PORTAL_ORIGIN": None},
            {"PORTAL_RELEASE": None},
            {"TERMINAL_ORIGIN": None},
            {"CBG_ENVIRONMENT": " staging"},
            {"PUBLIC_BASE_URL": "https://portal-staging.classboardgames.com/"},
            {"PORTAL_ORIGIN": " https://portal-staging.classboardgames.com"},
            {"PORTAL_ORIGIN": "https://portal-staging.classboardgames.com.attacker.example"},
            {"TERMINAL_ORIGIN": "https://terminal-staging.classboardgames.com "},
            {"TERMINAL_ORIGIN": "https://terminal-staging.classboardgames.com/path"},
            {"TERMINAL_ORIGIN": "http://terminal-staging.classboardgames.com"},
            {"TERMINAL_ORIGIN": "https://terminal-staging.classboardgames.com:443"},
            {"TERMINAL_LAUNCH_ENABLED": "sometimes"},
            {"SESSION_COOKIE_SECURE": "0"},
            {"MAX_GAME_PACKAGE_BYTES": "10485760"},
            {"CBG_DEV": "1"},
            {"SECRET_KEY": None},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                completed = self.run_python("from app import config", **overrides)
                self.assertEqual(completed.returncode, 2, completed.stderr)

    def test_launch_requires_a_separate_dedicated_keyring(self):
        missing = self.run_python(
            "from app import config", TERMINAL_LAUNCH_ENABLED="1"
        )
        self.assertEqual(missing.returncode, 2)

        reused = self.run_python(
            "from app import config",
            TERMINAL_LAUNCH_ENABLED="1",
            LAUNCH_HMAC_KEYRING=json.dumps({"stage_2026": TEST_FLASK_SECRET}),
            LAUNCH_HMAC_ACTIVE_KID="stage_2026",
        )
        self.assertEqual(reused.returncode, 2)
        self.assertNotIn(TEST_FLASK_SECRET, reused.stderr)

        lifecycle_blocked = self.run_python(
            "from app import config",
            TERMINAL_LAUNCH_ENABLED="1",
            LAUNCH_HMAC_KEYRING=json.dumps({"stage_2026": TEST_LAUNCH_SECRET}),
            LAUNCH_HMAC_ACTIVE_KID="stage_2026",
        )
        self.assertEqual(lifecycle_blocked.returncode, 2)
        self.assertIn("lifecycle reconciliation", lifecycle_blocked.stderr)
        self.assertNotIn(
            TEST_LAUNCH_SECRET,
            lifecycle_blocked.stdout + lifecycle_blocked.stderr,
        )

    def test_dedicated_production_defaults_and_host_only_cookie(self):
        completed = self.run_python(
            "import json; from app import create_app, config; app=create_app(); "
            "r=app.test_client().get('/login', base_url=config.PUBLIC_BASE_URL); "
            "print(json.dumps({'base':config.PUBLIC_BASE_URL,'origin':config.PORTAL_ORIGIN,"
            "'status':r.status_code,'cookie':r.headers.get('Set-Cookie',''),"
            "'enabled':config.TERMINAL_LAUNCH_ENABLED}))",
            CBG_ENVIRONMENT="production", PUBLIC_BASE_URL=None, PORTAL_ORIGIN=None,
            TERMINAL_ORIGIN=None,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertEqual(value['base'], 'https://portal.classboardgames.com')
        self.assertEqual(value['origin'], value['base'])
        self.assertEqual(value['status'], 200)
        self.assertFalse(value['enabled'])
        for attribute in ('Secure', 'HttpOnly', 'Path=/'):
            self.assertIn(attribute, value['cookie'])
        self.assertNotIn('Domain=', value['cookie'])

    def test_mixed_production_host_and_mount_configuration_fails_closed(self):
        for origin, base in (
            ('https://portal.classboardgames.com', 'https://portal.classboardgames.com/upload'),
            ('https://portal.classboardgames.com', 'https://unrelated.example'),
            ('https://portal.classboardgames.com', 'http://portal.classboardgames.com'),
            ('https://portal.classboardgames.com', 'https://portal.classboardgames.com?x=1'),
            ('https://classboardgames.com', 'https://portal.classboardgames.com'),
        ):
            with self.subTest(origin=origin, base=base):
                completed = self.run_python(
                    'from app import config', CBG_ENVIRONMENT='production',
                    PUBLIC_BASE_URL=base, PORTAL_ORIGIN=origin, TERMINAL_ORIGIN=None,
                )
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertNotIn(TEST_FLASK_SECRET, completed.stdout + completed.stderr)

    def test_legacy_production_configuration_is_preserved_and_staging_launch_cannot_escape(self):
        production = self.run_python(
            "import json; from app import config; print(json.dumps({"
            "'environment':config.CBG_ENVIRONMENT,'portal':config.PORTAL_ORIGIN,"
            "'cookie':config.SESSION_COOKIE_NAME,'enabled':config.TERMINAL_LAUNCH_ENABLED}))",
            CBG_ENVIRONMENT="production",
            CBG_DEV="0",
            PUBLIC_BASE_URL="https://classboardgames.com/upload",
            PORTAL_ORIGIN=None,
            PORTAL_RELEASE=None,
            TERMINAL_ORIGIN=None,
            TERMINAL_LAUNCH_ENABLED="0",
            LAUNCH_HMAC_KEYRING=None,
            LAUNCH_HMAC_ACTIVE_KID=None,
            SESSION_COOKIE_SECURE="1",
        )
        self.assertEqual(production.returncode, 0, production.stderr)
        value = json.loads(production.stdout)
        self.assertEqual(value["environment"], "production")
        self.assertEqual(value["portal"], "https://classboardgames.com")
        self.assertEqual(value["cookie"], "__Host-cbg_portal_session")
        self.assertFalse(value["enabled"])

        forbidden = self.run_python(
            "from app import config",
            CBG_ENVIRONMENT="production",
            CBG_DEV="0",
            PUBLIC_BASE_URL="https://classboardgames.com/upload",
            PORTAL_ORIGIN=None,
            PORTAL_RELEASE=None,
            TERMINAL_ORIGIN=PRODUCTION_TERMINAL,
            TERMINAL_LAUNCH_ENABLED="1",
            LAUNCH_HMAC_KEYRING=json.dumps({"production_1": TEST_LAUNCH_SECRET}),
            LAUNCH_HMAC_ACTIVE_KID="production_1",
            SESSION_COOKIE_SECURE="1",
        )
        self.assertEqual(forbidden.returncode, 2)
        self.assertNotIn(TEST_LAUNCH_SECRET, forbidden.stdout + forbidden.stderr)

    def test_documented_loopback_development_setup_still_starts_fail_closed(self):
        local = self.run_python(
            "from app import config; print(config.PUBLIC_BASE_URL)",
            CBG_ENVIRONMENT="production",
            CBG_DEV="1",
            PUBLIC_BASE_URL="http://127.0.0.1:5050",
            PORTAL_ORIGIN=None,
            PORTAL_RELEASE=None,
            TERMINAL_ORIGIN=None,
            TERMINAL_LAUNCH_ENABLED="0",
            LAUNCH_HMAC_KEYRING=None,
            LAUNCH_HMAC_ACTIVE_KID=None,
            SESSION_COOKIE_SECURE="0",
        )
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertEqual(local.stdout.strip(), "http://127.0.0.1:5050")

    def test_identity_marker_is_exact_non_cacheable_and_stateless(self):
        completed = self.run_python(
            "import json; from app import create_app; app=create_app(); c=app.test_client(); "
            "r=c.get('/.well-known/classboard-terminal-staging.json'); "
            "print(json.dumps({'status':r.status_code,'body':r.get_json(),"
            "'cache':r.headers.get('Cache-Control'),'cookie':r.headers.get('Set-Cookie'),"
            "'type':r.headers.get('Content-Type'),'size':len(r.data)}))"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertEqual(value["status"], 200)
        self.assertEqual(
            set(value["body"]),
            {
                "schemaVersion", "service", "environment", "portalOrigin",
                "terminalOrigin", "release", "terminalIntegration", "launchEnabled",
            },
        )
        self.assertEqual(value["body"]["terminalIntegration"], "installed")
        self.assertFalse(value["body"]["launchEnabled"])
        self.assertIn("no-store", value["cache"])
        self.assertIsNone(value["cookie"])
        self.assertTrue(value["type"].startswith("application/json"))
        self.assertLessEqual(value["size"], 4096)

    def test_staging_cookie_is_host_only_and_production_marker_is_absent(self):
        staging = self.run_python(
            "from app import create_app; r=create_app().test_client().get('/'); "
            "print(r.headers.get('Set-Cookie',''))"
        )
        self.assertEqual(staging.returncode, 0, staging.stderr)
        cookie = staging.stdout.strip()
        self.assertIn("__Host-cbg_portal_staging=", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Path=/", cookie)
        self.assertNotIn("Domain=", cookie)

        production = self.run_python(
            "from app import create_app; print(create_app().test_client().get("
            "'/.well-known/classboard-terminal-staging.json').status_code)",
            CBG_ENVIRONMENT="production",
            PUBLIC_BASE_URL="https://classboardgames.com/upload",
            PORTAL_ORIGIN=None,
            PORTAL_RELEASE=None,
            TERMINAL_ORIGIN=None,
            SESSION_COOKIE_SECURE="1",
        )
        self.assertEqual(production.returncode, 0, production.stderr)
        self.assertEqual(production.stdout.strip(), "404")


if __name__ == "__main__":
    unittest.main()
