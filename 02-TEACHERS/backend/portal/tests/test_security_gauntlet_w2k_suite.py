"""Wave-2 Lane K: mutation contracts for wave-1 tests that were lying.

These assertions must fail if the named protection is deleted, weakened, or
moved to a layer the original test did not observe (fixture vs deployable,
config vs Set-Cookie, constant vs invariant 24, CSP substring vs first-wins).
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-w2k-secret-key-32c")

from app.services.game_validate import (  # noqa: E402
    MAX_ARCHIVE_PATH_DEPTH,
    extract_zip_to,
    validate_html_document,
    validate_zip_bytes,
)
from tests.test_security_gauntlet import (  # noqa: E402
    _first_csp_directive,
    _fresh_env,
    _zip_bytes,
)


class W2KMutationContractTests(unittest.TestCase):
    def test_path_depth_invariant_is_twenty_four_not_the_imported_constant(self):
        self.assertEqual(MAX_ARCHIVE_PATH_DEPTH, 24)
        at_limit = "/".join(["n"] * 23) + "/x.js"
        too_deep = "/".join(["n"] * 24) + "/x.js"
        self.assertEqual(at_limit.count("/") + 1, 24)
        self.assertEqual(too_deep.count("/") + 1, 25)
        ok = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (at_limit, "x"),
        ]))
        self.assertTrue(ok["ok"], ok)
        bad = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (too_deep, "x"),
        ]))
        self.assertFalse(bad["ok"], bad)

    def test_unescape_only_javascript_entities_are_rejected(self):
        samples = (
            '<!doctype html><a href="'
            "&#106;&#97;&#118;&#97;&#115;&#99;&#114;&#105;&#112;&#116;&#58;alert(1)"
            '">x</a>',
            '<!doctype html><a href="javascript&amp;#58;alert(1)">x</a>',
            '<!doctype html><a href="java&#115;cript:alert(1)">x</a>',
        )
        for html in samples:
            with self.subTest(html=html):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any("javascript:" in item for item in result["errors"]),
                    result["errors"],
                )

    def test_svg_and_css_layers_are_independent_of_html_index(self):
        svg = _zip_bytes([
            ("index.html", "<!doctype html><html><img src='icon.svg'></html>"),
            (
                "icon.svg",
                "<svg xmlns='http://www.w3.org/2000/svg'>"
                "<iframe src='https://evil.example'></iframe></svg>",
            ),
        ])
        svg_result = validate_zip_bytes(svg)
        self.assertFalse(svg_result["ok"], svg_result)
        self.assertTrue(any("iframe" in item.lower() for item in svg_result["errors"]))

        css = _zip_bytes([
            ("index.html", "<!doctype html><html><link rel='stylesheet' href='x.css'></html>"),
            ("x.css", 'body{background:url("javascript:alert(1)")}'),
        ])
        css_result = validate_zip_bytes(css)
        self.assertFalse(css_result["ok"], css_result)
        self.assertTrue(any("javascript:" in item for item in css_result["errors"]))

    def test_extract_path_is_exercised_on_known_safe_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            payload = _zip_bytes([
                ("index.html", "<!doctype html><html></html>"),
                ("assets/ok.js", "window.ok=true"),
            ])
            self.assertTrue(validate_zip_bytes(payload)["ok"])
            extract_zip_to(payload, dest)
            self.assertTrue((dest / "assets" / "ok.js").is_file())
            for found in dest.rglob("*"):
                if found.is_file():
                    found.resolve().relative_to(dest.resolve())

    def test_deployable_worker_not_fixture_carries_child_src_none(self):
        from tests.test_security_gauntlet_w2i_worker import (
            REVIEWED_PLAYER_WORKER_SHA256,
            assert_reviewed_worker_pair,
        )

        fixture = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
        deployable = ROOT.parent / "cloudflare/player-worker.js"
        assert_reviewed_worker_pair(fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256)
        text = deployable.read_text(encoding="utf-8")
        self.assertIn("child-src 'none'", text)
        self.assertNotIn("child-src *", text)
        self.assertIn("frame-src 'none'", text)
        idx = text.index("child-src 'none'")
        prefix = text[:idx]
        self.assertNotRegex(prefix[-40:], r"child-src\s+\*")

    def test_csp_parser_uses_first_child_src_directive(self):
        self.assertEqual(
            _first_csp_directive("child-src *; child-src 'none'", "child-src"),
            "*",
        )
        self.assertEqual(
            _first_csp_directive("child-src 'none'; child-src *", "child-src"),
            "'none'",
        )
        self.assertEqual(_first_csp_directive("frame-src 'none'", "child-src"), "")


class W2KEmittedCookieTests(unittest.TestCase):
    def test_production_set_cookie_uses_host_prefix(self):
        import subprocess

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
                "SECRET_KEY": "production-gauntlet-secret-key-32c",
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
                cwd=ROOT,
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


class W2KPlayerFrameCspTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self):
        response = self.client.get("/")
        response.close()
        with self.client.session_transaction() as session:
            return session["_csrf"]

    def test_live_play_frame_first_child_src_is_none(self):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    "w2kplayer",
                    "w2kplayer@example.com",
                    hash_password("SecurePass!23"),
                    "w2kplayer",
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            licence = fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")
        self.client.post(
            "/login",
            data={
                "login": "w2kplayer",
                "password": "SecurePass!23",
                "csrf_token": self._csrf(),
            },
        )
        created = self.client.post(
            "/dashboard/games/new",
            data={
                "title": "W2K Playable",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body><button>Play</button></body></html>",
                "licence_id": str(licence["id"]),
                "action": "publish",
                "ownership_attested": "1",
                "csrf_token": self._csrf(),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 302)
        with get_db() as db:
            game = fetchone(db, "SELECT slug FROM games WHERE owner_id = (SELECT id FROM users WHERE username='w2kplayer')")
        frame = self.app.test_client().get(f"/play-frame/{game['slug']}")
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        csp = frame.headers.get("Content-Security-Policy", "")
        self.assertEqual(_first_csp_directive(csp, "child-src"), "'none'")
        self.assertNotEqual(_first_csp_directive(csp, "child-src"), "*")


if __name__ == "__main__":
    unittest.main()
