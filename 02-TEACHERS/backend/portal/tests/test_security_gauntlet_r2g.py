"""Wave-2 LOOP-2 Round 2 Lane G: leftover Flask/server primitives (CBG-SEC-098–102).

Seeds: encoded open-redirect leftovers, encoded/substring player CSP,
ZIP/zlib 500s on non-upload routes, __Host- vs debug, SSTI in flash/errors,
header-set completeness vs player overwrite.
"""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")
os.environ.setdefault("SESSION_COOKIE_SECURE", "0")

PORTAL_ORIGIN = "https://portal.classboardgames.com"
PROD_SECRET = "production-gauntlet-secret-key-32c"
DEV_SECRET = "security-gauntlet-secret-key-32chars!!"
HOST_PROD = "__Host-cbg_portal_session"
LEGACY_COOKIE = "cbg_portal_session"
PORTAL_HTML = "<!DOCTYPE html><html><body><button>Play</button></body></html>"
PORTAL_CSP_SCRIPT = "script-src 'self'"
PLAYER_SANDBOX = "sandbox"
SSTI_TITLE = "{{7*7}}{{config.SECRET_KEY}}{% print config %}"

UNSAFE_NEXT_LEFTOVERS = (
    "/%c0%af%c0%afevil.example",
    "/%e0%80%af%e0%80%afevil.example",
    "/%ef%bc%8f%ef%bc%8fevil.example",
    "/%e2%88%95%e2%88%95evil.example",
    "/%e2%81%84%e2%81%84evil.example",
    "/\u2215\u2215evil.example",
    "/\uff0f\uff0fevil.example",
    "/\u2044\u2044evil.example",
    "/%25252f%25252fevil.example",
    "/%252f%252fevil.example",
    "/%2e%2e/%2e%2e/evil.example",
    "/foo/../../evil.example",
    "/%2e%2e//evil.example",
    "/%u002f%u002fevil.example",
    "/\u2024\u2024/evil.example",
    "/．．／evil.example",
    "/\u2216\u2216evil.example",
    "/%C0%AF%C0%AFevil.example",
    "/%2E%2E/%2F%2Fevil.example",
    "/foo%2f%2fevil.example",
)

SAFE_NEXT = (
    "/dashboard/games",
    "/explore?q=phonics",
    "/dashboard",
)


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r2g.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": DEV_SECRET,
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
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _production_env(tmpdir, **overrides):
    env = {
        name: os.environ[name]
        for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
        if name in os.environ
    }
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "0",
            "FLASK_ENV": "production",
            "CBG_ENVIRONMENT": "production",
            "SECRET_KEY": PROD_SECRET,
            "PUBLIC_BASE_URL": PORTAL_ORIGIN,
            "PORTAL_ORIGIN": PORTAL_ORIGIN,
            "SESSION_COOKIE_SECURE": "1",
            "BASE_PATH": "",
            "STORAGE_ROOT": tmpdir,
            "DATABASE_PATH": str(Path(tmpdir) / "portal.sqlite3"),
            "DATABASE_URL": "",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
            "HSTS_MAX_AGE": "86400",
            "MAIL_ENABLED": "0",
            "TRUST_PROXY": "0",
            "ADMIN_BOOTSTRAP_USERNAME": "",
            "ADMIN_BOOTSTRAP_EMAIL": "",
            "ADMIN_BOOTSTRAP_PASSWORD": "",
        }
    )
    for name, value in overrides.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


def _run_prod(code, tmpdir, **overrides):
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(ROOT),
        env=_production_env(tmpdir, **overrides),
        text=True,
        capture_output=True,
        timeout=45,
        check=False,
    )


def _assert_internal_location(test, location):
    test.assertTrue(location.startswith("/"), location)
    test.assertFalse(location.startswith("//"), location)
    test.assertNotIn("://", location)
    test.assertNotIn("\\", location)
    test.assertNotIn("\r", location)
    test.assertNotIn("\n", location)
    test.assertNotIn("javascript:", location.lower())
    parts = urlsplit(location)
    test.assertFalse(parts.scheme)
    test.assertFalse(parts.netloc)


def _assert_portal_csp(test, response, *, html=True):
    csp = response.headers.get("Content-Security-Policy") or ""
    test.assertIn(PORTAL_CSP_SCRIPT, csp)
    test.assertNotIn("sandbox allow-scripts", csp)
    test.assertNotIn("allow-same-origin", csp)
    if html:
        test.assertIn(b"<html", response.data.lower())


def _assert_player_error_csp(test, response):
    csp = response.headers.get("Content-Security-Policy") or ""
    test.assertIn(PLAYER_SANDBOX, csp)
    test.assertIn("default-src 'none'", csp)
    test.assertNotIn(PORTAL_CSP_SCRIPT, csp)
    test.assertEqual(response.content_type, "text/plain; charset=utf-8")
    test.assertIn(b"Player resource unavailable.", response.data)
    test.assertFalse(response.headers.get("Set-Cookie"))


def _assert_no_disclosure(test, response, *secrets):
    body = response.get_data(as_text=True)
    test.assertNotIn("Traceback", body)
    test.assertNotIn("Werkzeug Debugger", body)
    test.assertNotIn("zlib.error", body)
    test.assertNotIn("Error -3", body)
    for secret in secrets:
        if secret:
            test.assertNotIn(secret, body)


class DevCookieVsHostPrefixTests(unittest.TestCase):
    """CBG-SEC-100: debug/dev flags must not drop __Host- on an https origin."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _cookie_probe(self, **overrides):
        code = r"""
import json
from app import create_app, config
app = create_app()
r = app.test_client().get("/login", base_url=config.PUBLIC_BASE_URL)
print(json.dumps({
    "status": r.status_code,
    "cookie": r.headers.get("Set-Cookie") or "",
    "name": config.SESSION_COOKIE_NAME,
    "secure": bool(config.SESSION_COOKIE_SECURE),
    "dev": bool(config.IS_DEV),
    "debug": bool(app.debug),
    "domain": "Domain=" in (r.headers.get("Set-Cookie") or ""),
}))
"""
        completed = _run_prod(code, self.tmp.name, **overrides)
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        return json.loads(completed.stdout)

    def test_dev_flag_on_https_production_origin_keeps_host_prefix(self):
        payload = self._cookie_probe(CBG_DEV="1", SESSION_COOKIE_SECURE=None)
        self.assertTrue(payload["dev"])
        self.assertFalse(payload["debug"])
        self.assertTrue(payload["secure"])
        self.assertEqual(payload["name"], HOST_PROD)
        self.assertTrue(payload["cookie"].startswith(f"{HOST_PROD}="), payload["cookie"])
        self.assertIn("Secure", payload["cookie"])
        self.assertIn("HttpOnly", payload["cookie"])
        self.assertIn("Path=/", payload["cookie"])
        self.assertFalse(payload["domain"])
        first = payload["cookie"].split(";", 1)[0]
        self.assertTrue(first.startswith(f"{HOST_PROD}="), first)
        self.assertFalse(first.startswith(f"{LEGACY_COOKIE}="), first)

    def test_flask_env_development_on_https_origin_keeps_host_prefix(self):
        payload = self._cookie_probe(
            FLASK_ENV="development",
            CBG_DEV="0",
            SESSION_COOKIE_SECURE=None,
        )
        self.assertTrue(payload["dev"])
        self.assertFalse(payload["debug"])
        self.assertTrue(payload["cookie"].startswith(f"{HOST_PROD}="), payload["cookie"])
        self.assertIn("Secure", payload["cookie"])
        self.assertFalse(payload["domain"])

    def test_flask_debug_does_not_rename_or_unsecure_the_cookie(self):
        payload = self._cookie_probe(FLASK_DEBUG="1")
        self.assertFalse(payload["debug"])
        self.assertTrue(payload["cookie"].startswith(f"{HOST_PROD}="), payload["cookie"])
        self.assertIn("Secure", payload["cookie"])

    def test_host_header_does_not_add_cookie_domain(self):
        code = r"""
import json
from app import create_app
app = create_app()
r = app.test_client().get(
    "/login",
    headers={"Host": "evil.example"},
    base_url="https://portal.classboardgames.com",
)
cookie = r.headers.get("Set-Cookie") or ""
body = r.get_data(as_text=True)
print(json.dumps({
    "cookie": cookie,
    "domain": "Domain=" in cookie,
    "reflected": "evil.example" in body,
    "location": r.headers.get("Location") or "",
}))
"""
        completed = _run_prod(code, self.tmp.name)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["cookie"].startswith(f"{HOST_PROD}="))
        self.assertFalse(payload["domain"])
        self.assertFalse(payload["reflected"])
        self.assertNotIn("evil.example", payload["location"])


class Round2ServerGauntlet(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app.factory import create_app

        self.app = create_app()
        self.app.config["TESTING"] = False
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/login")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _create_user(self, username="r2gteacher", display_name=None):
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
                    username,
                    f"{username}@example.test",
                    hash_password("SecurePass!23"),
                    display_name if display_name is not None else username,
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login(self, username, password="SecurePass!23", client=None, next_url=None, form_next=None):
        client = client or self.client
        token = self._csrf(client)
        data = {"csrf_token": token, "login": username, "password": password}
        if form_next is not None:
            data["next"] = form_next
        kwargs = {}
        if next_url is not None:
            kwargs["query_string"] = {"next": next_url}
        response = client.post("/login", data=data, **kwargs)
        status = response.status_code
        location = response.headers.get("Location") or ""
        response.close()
        return client, status, location

    def _licence_id(self):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]

    def _create_game(self, client, **fields):
        payload = {
            "title": fields.get("title", "Safe Title"),
            "summary": fields.get("summary", ""),
            "description": fields.get("description", ""),
            "ingest_path": fields.get("ingest_path", "paste"),
            "html": fields.get("html", PORTAL_HTML),
            "licence_id": str(self._licence_id()),
            "action": fields.get("action", "publish"),
        }
        if payload["action"] == "publish":
            payload["ownership_attested"] = "1"
        return self._post("/dashboard/games/new", payload, client=client, content_type="multipart/form-data")

    def _post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        return client.post(path, data=payload, **kwargs)

    def _last_game(self, username):
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            return fetchone(
                db,
                "SELECT * FROM games WHERE owner_id = ? ORDER BY id DESC LIMIT 1",
                (owner["id"],),
            )

    # --- CBG-SEC-098 leftover open-redirect encodings ---

    def test_login_next_rejects_overlong_and_unicode_slash_encodings(self):
        self._create_user("rediruser")
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            for candidate in UNSAFE_NEXT_LEFTOVERS:
                with self.subTest(helper=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)
            for candidate in SAFE_NEXT:
                with self.subTest(safe=candidate):
                    self.assertEqual(_safe_internal_next(candidate), candidate)

        for candidate in UNSAFE_NEXT_LEFTOVERS:
            with self.subTest(login=candidate):
                client = self.app.test_client()
                _client, status, location = self._login("rediruser", client=client, next_url=candidate)
                self.assertEqual(status, 302)
                _assert_internal_location(self, location)
                self.assertTrue(location.endswith("/dashboard"), location)
                self.assertNotIn("evil.example", urlsplit(location).netloc.lower())

        _client, status, location = self._login(
            "rediruser", client=self.app.test_client(), next_url="/dashboard/games"
        )
        self.assertEqual(status, 302)
        self.assertEqual(location, "/dashboard/games")

    def test_login_form_next_is_ignored_and_query_mutations_stay_on_origin(self):
        self._create_user("formnext")
        _client, status, location = self._login(
            "formnext",
            client=self.app.test_client(),
            next_url="/dashboard/games",
            form_next="//evil.example",
        )
        self.assertEqual(status, 302)
        self.assertEqual(location, "/dashboard/games")

        extra = (
            "/%c0%2f%c0%2fevil.example",
            "/%25%32%66%25%32%66evil.example",
            "/\\u2215\\u2215evil.example",
            "/explore?next=//evil.example",
        )
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            for candidate in extra:
                with self.subTest(extra=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)

    # --- CBG-SEC-099 encoded / slashless player CSP ---

    def test_slashless_and_percent_encoded_player_paths_keep_player_csp(self):
        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/game-asset"), "asset")
        self.assertEqual(player_surface_kind("/game-asset/"), "asset")
        self.assertEqual(player_surface_kind("/%70lay-frame"), "frame")
        self.assertEqual(player_surface_kind("/%70lay-frame/missing"), "frame")
        self.assertEqual(player_surface_kind("/%67ame-asset"), "asset")
        self.assertEqual(player_surface_kind("/play-frame%2fmissing"), "frame")
        self.assertFalse(player_surface_kind("/x/play-frame/y"))
        self.assertFalse(player_surface_kind("/play-frame-not-a-player"))
        self.assertFalse(player_surface_kind("/game-assets"))

        for path in (
            "/game-asset",
            "/game-asset/",
            "/%70lay-frame",
            "/%70lay-frame/missing",
            "/%67ame-asset/missing/x.js",
            "/play-frame%2fmissing",
            "/play%2dframe/missing",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                _assert_player_error_csp(self, response)
                _assert_no_disclosure(self, response, DEV_SECRET)
                response.close()

        for path in (
            "/x/play-frame/y",
            "/dashboard/game-asset/x",
            "/play-frame-not-a-player",
            "/game-assets",
        ):
            with self.subTest(portal=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 404)
                _assert_portal_csp(self, response)
                _assert_no_disclosure(self, response, DEV_SECRET)
                response.close()

        # One extra unquote of %2570 still classifies as play-frame, so the
        # response stays a cookieless player error instead of portal HTML.
        double = self.client.get("/%2570lay-frame/x")
        _assert_player_error_csp(self, double)
        double.close()

    # --- CBG-SEC-101 ZIP/zlib 500 on non-upload routes ---

    def test_non_upload_zip_and_zlib_failures_do_not_disclose(self):
        token = self._csrf()
        gzip_junk = self.client.post(
            "/login",
            data=b"\x1f\x8b junk",
            content_type="application/x-www-form-urlencoded",
            headers={"Content-Encoding": "gzip"},
        )
        self.assertIn(gzip_junk.status_code, (400, 413, 415, 500))
        _assert_no_disclosure(self, gzip_junk, DEV_SECRET)
        _assert_portal_csp(self, gzip_junk)
        gzip_junk.close()

        deflate_junk = self.client.post(
            "/login",
            data=b"xxxx",
            content_type="application/x-www-form-urlencoded",
            headers={"Content-Encoding": "deflate"},
        )
        self.assertIn(deflate_junk.status_code, (400, 413, 415, 500))
        _assert_no_disclosure(self, deflate_junk, DEV_SECRET)
        deflate_junk.close()

        zip_ct = self.client.post(
            "/login",
            data=b"PK\x03\x04" + b"\x00" * 40,
            content_type="application/zip",
        )
        self.assertIn(zip_ct.status_code, (400, 413, 415))
        _assert_no_disclosure(self, zip_ct, DEV_SECRET)
        zip_ct.close()

        missing = self.client.get("/download/no-such.zip")
        self.assertEqual(missing.status_code, 404)
        body = missing.get_data(as_text=True)
        self.assertNotIn("Player resource unavailable.", body)
        self.assertIn("Teachers.games", body)
        _assert_portal_csp(self, missing)
        _assert_no_disclosure(self, missing, DEV_SECRET)
        missing.close()

        def boom(*args, **kwargs):
            raise zlib.error("Error -3 while decompressing data: invalid block type")

        self.app.view_functions["play_api.download_source"] = boom
        exploded = self.client.get("/download/r2g-zlib.zip")
        self.assertEqual(exploded.status_code, 500)
        _assert_no_disclosure(self, exploded, DEV_SECRET)
        _assert_portal_csp(self, exploded)
        self.assertIn("Something went wrong", exploded.get_data(as_text=True))
        exploded.close()

        gzip_ok = gzip.compress(b"csrf_token=" + token.encode() + b"&login=x&password=y")
        encoded = self.client.post(
            "/forgot-password",
            data=gzip_ok,
            content_type="application/x-www-form-urlencoded",
            headers={"Content-Encoding": "gzip"},
        )
        self.assertNotEqual(encoded.status_code, 200)
        _assert_no_disclosure(self, encoded, DEV_SECRET)
        encoded.close()

    # --- CBG-SEC-102 SSTI flash / error titles ---

    def test_ssti_in_flash_errors_and_game_titles_is_not_executed(self):
        self._create_user("sstiflash", display_name=SSTI_TITLE)
        _client, status, _location = self._login("sstiflash")
        self.assertEqual(status, 302)
        dashboard = self.client.get("/dashboard")
        body = dashboard.get_data(as_text=True)
        self.assertNotRegex(body, r">\s*49\s*<")
        self.assertNotIn(DEV_SECRET, body)
        self.assertNotIn("Traceback", body)
        dashboard.close()

        created = self._create_game(
            self.client,
            title=SSTI_TITLE,
            summary="{{7*7}}",
            description="{% print config %}",
        )
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        loc = created.headers.get("Location") or "/dashboard"
        created.close()
        edit = self.client.get(loc)
        edit_body = edit.get_data(as_text=True)
        self.assertIn("{{7*7}}", edit_body)
        # Inspect the attacker-controlled fields; 49 is also a legitimate age
        # option now, so a whole-document numeric scan is no longer meaningful.
        self.assertIn('value="' + SSTI_TITLE + '"', edit_body)
        self.assertIn('name="summary" value="{{7*7}}"', edit_body)
        self.assertIn("{% print config %}</textarea>", edit_body)
        self.assertNotIn(DEV_SECRET, edit_body)
        edit.close()

        with self.client.session_transaction() as session:
            session["_flashes"] = [("success", SSTI_TITLE), ("error", "{{request.environ}}")]
        flashed = self.client.get("/dashboard")
        flash_body = flashed.get_data(as_text=True)
        self.assertIn("{{7*7}}", flash_body)
        self.assertNotRegex(flash_body, r">\s*49\s*<")
        self.assertNotIn(DEV_SECRET, flash_body)
        flashed.close()

        for path in ("/games/{{7*7}}", "/no-such-r2g", "/games/%7B%7B7*7%7D%7D"):
            response = self.client.get(path)
            page = response.get_data(as_text=True)
            self.assertNotRegex(page, r">\s*49\s*<")
            self.assertNotIn(DEV_SECRET, page)
            self.assertNotIn("Traceback", page)
            response.close()

    # --- CBG-SEC-102 header completeness vs player overwrite ---

    def test_player_overwrite_keeps_nosniff_and_does_not_portalize_frames(self):
        self._create_user("hdruser")
        teacher, status, _location = self._login("hdruser", client=self.app.test_client())
        self.assertEqual(status, 302)
        created = self._create_game(teacher, title="Header Probe")
        self.assertEqual(created.status_code, 302, created.get_data(as_text=True)[:400])
        created.close()
        game = self._last_game("hdruser")

        frame = teacher.get(f"/play-frame/{game['slug']}")
        self.assertEqual(frame.status_code, 200)
        csp = frame.headers.get("Content-Security-Policy") or ""
        self.assertIn(PLAYER_SANDBOX, csp)
        self.assertIn("child-src 'none'", csp)
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn("script-src 'self'; frame-src 'self'", csp)
        self.assertEqual(frame.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIsNone(frame.headers.get("X-Frame-Options"))
        self.assertFalse(frame.headers.get("Set-Cookie"))
        self.assertIn("fullscreen=()", frame.headers.get("Permissions-Policy") or "")
        self.assertIn("no-store", frame.headers.get("Cache-Control") or "")
        frame.close()

        portal = teacher.get("/")
        _assert_portal_csp(self, portal)
        # D101 follow-up: a page that names no framer refuses every frame (a game may send its own frame to it).
        self.assertEqual(portal.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(portal.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertNotIn("fullscreen=()", portal.headers.get("Permissions-Policy") or "")
        portal.close()

        wrapper = teacher.get(f"/games/{game['slug']}/play")
        wrap_csp = wrapper.headers.get("Content-Security-Policy") or ""
        self.assertIn(PORTAL_CSP_SCRIPT, wrap_csp)
        self.assertNotIn("sandbox allow-scripts allow-pointer-lock", wrap_csp)
        self.assertEqual(wrapper.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-ancestors 'none'", wrap_csp)
        wrapper.close()

        asset_miss = teacher.get("/game-asset")
        _assert_player_error_csp(self, asset_miss)
        self.assertEqual(asset_miss.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIsNone(asset_miss.headers.get("X-Frame-Options"))
        asset_miss.close()

    def test_header_and_csp_mutations_still_hold(self):
        """Iteration-2/3 mutations: extra encodings, methods, and error paths."""
        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/play-frame"), "frame")
        self.assertEqual(player_surface_kind("/PLAY-FRAME/x"), "")
        self.assertEqual(player_surface_kind("/game-asset"), "asset")

        for path, player in (
            ("/PLAY-FRAME/x", False),
            ("/game-asset", True),
            ("/%70lay-frame/", True),
            ("/play-frame?", True),
            ("/health", False),
        ):
            response = self.client.get(path)
            csp = response.headers.get("Content-Security-Policy") or ""
            if player:
                self.assertIn(PLAYER_SANDBOX, csp, path)
                self.assertFalse(response.headers.get("Set-Cookie"), path)
            else:
                self.assertIn(PORTAL_CSP_SCRIPT, csp, path)
            self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
            _assert_no_disclosure(self, response, DEV_SECRET)
            response.close()

        posted = self.client.post("/play-frame/missing", data={"x": "1"})
        self.assertEqual(posted.status_code, 405)
        _assert_player_error_csp(self, posted)
        posted.close()


if __name__ == "__main__":
    unittest.main()
