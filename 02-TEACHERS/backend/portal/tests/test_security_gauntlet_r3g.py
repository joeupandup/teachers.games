"""Wave-2 LOOP-2 Round 3 Lane G: leftover Flask/server primitives (CBG-SEC-158–162).

Seeds (round-2 leftovers, not a re-report of 038–042 or 098–102):
158  merge_slashes 308 HTML on non-player routes (Host-absolute Location)
159  fullwidth / leftover `next` encodings (106 residual `.` / `#javascript:`)
160  zlib 500 leftovers (Content-Encoding, download send_file, 409 HTML)
161  DEBUG / SECRET_KEY leftovers (TESTING/PROPAGATE pin, weak 24-char keys)
162  SSTI in new flash / error paths (415, 409, 400 allowlist, verify-email)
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
PORTAL_CSP_SCRIPT = "script-src 'self'"
PLAYER_SANDBOX = "sandbox"
SSTI = "{{7*7}}{{config.SECRET_KEY}}{% print config %}"

UNSAFE_NEXT_R3 = (
    "/././evil.example",
    "/dashboard/./games",
    "/dashboard/games/.",
    "/dashboard/games#javascript:alert(1)",
    "/dashboard/games#javascript:alert(1)",
    "/explore#javascript:alert(1)",
    "/／evil.example",
    "/＼evil.example",
    "/%EF%BC%8Fevil.example",
    "/\uff0f\uff0fevil.example",
    "/\u2215\u2215evil.example",
    "/\u29f8evil.example",
    "/\u2044evil.example",
    "/%c0%af%c0%afevil.example",
    "/%252f%252fevil.example",
    "/foo/../../evil.example",
    "/.%2e/evil.example",
    "/dashboard/games?next=//evil.example",
)

SAFE_NEXT = (
    "/dashboard/games",
    "/explore?q=phonics",
    "/dashboard",
)

MERGE_SLASH_PORTAL_PATHS = (
    "/admin//users",
    "/games//x",
    "/download//no-such.zip",
    "/game-thumb//x",
    "/dashboard//games",
    "/teachers//bob",
    "/games/x//play",
    "/games/x//source",
    "/categories//phonics",
    "/dashboard/games//new",
    "/settings//profile",
    "/static//css/portal.css",
)

WEAK_SECRETS = (
    "passwordpasswordpassword",
    "secretsecretsecretsecret",
    "changemechangemechangeme1",
    "aaaaaaaaaaaaaaaaaaaaaaaa",
    "123456789012345678901234",
    "classboardgamesclassboard",
    "dev-only-change-me-classboard-games-portal",
)


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r3g.sqlite3"),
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
    test.assertNotIn("#", location)
    parts = urlsplit(location)
    test.assertFalse(parts.scheme)
    test.assertFalse(parts.netloc)


def _assert_portal_csp(test, response, *, html=None):
    csp = response.headers.get("Content-Security-Policy") or ""
    test.assertIn(PORTAL_CSP_SCRIPT, csp)
    test.assertNotIn("sandbox allow-scripts", csp)
    if html is None:
        html = "html" in (response.content_type or "")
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
    test.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
    test.assertFalse(response.headers.get("Location"))


def _assert_no_disclosure(test, response, *secrets):
    body = response.get_data(as_text=True)
    test.assertNotIn("Traceback", body)
    test.assertNotIn("Werkzeug Debugger", body)
    test.assertNotIn("zlib.error", body)
    test.assertNotIn("Error -3", body)
    test.assertNotIn("Redirecting...", body)
    for secret in secrets:
        if secret:
            test.assertNotIn(secret, body)


def _assert_no_ssti(test, body):
    test.assertNotRegex(body, r">\s*49\s*<")
    test.assertNotIn(DEV_SECRET, body)
    test.assertNotIn(PROD_SECRET, body)
    test.assertNotIn("Traceback", body)


class DebugSecretLeftoverTests(unittest.TestCase):
    """CBG-SEC-161: leftover DEBUG/TESTING flags and weak 24-char secrets."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_app_pins_testing_and_propagate_false(self):
        code = (
            "import json; from app.factory import create_app; app=create_app(); "
            "print(json.dumps({"
            "'debug': bool(app.debug), "
            "'config_debug': bool(app.config.get('DEBUG')), "
            "'testing': bool(app.testing), "
            "'prop': app.config.get('PROPAGATE_EXCEPTIONS'), "
            "'trap': bool(app.config.get('TRAP_HTTP_EXCEPTIONS')), "
            "'merge': bool(app.url_map.merge_slashes), "
            "'cookie': app.config.get('SESSION_COOKIE_NAME'), "
            "}))"
        )
        completed = _run_prod(
            code,
            self.tmp.name,
            FLASK_DEBUG="1",
            TESTING="1",
            FLASK_TESTING="1",
            DEBUG="1",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["debug"])
        self.assertFalse(payload["config_debug"])
        self.assertFalse(payload["testing"])
        self.assertFalse(payload["prop"])
        self.assertFalse(payload["trap"])
        self.assertFalse(payload["merge"])
        self.assertEqual(payload["cookie"], HOST_PROD)

    def test_weak_twentyfour_char_secrets_are_fatal(self):
        for TEST_SECRET in WEAK_SECRETS:
            with self.subTest(secret=TEST_SECRET):
                completed = _run_prod(
                    "from app import config",
                    self.tmp.name,
                    SECRET_KEY=TEST_SECRET,
                    CBG_DEV="1",
                    SESSION_COOKIE_SECURE="0",
                )
                self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
                combined = completed.stderr + completed.stdout
                self.assertIn("SECRET_KEY", combined)
                self.assertNotIn(TEST_SECRET, combined)

    def test_mixed_twentyfour_char_secret_still_starts(self):
        TEST_SECRET = "r3g-ok-secret-key-24ch!!"
        self.assertEqual(len(TEST_SECRET), 24)
        completed = _run_prod(
            "from app import config; print('ok', len(config.SECRET_KEY))",
            self.tmp.name,
            SECRET_KEY=TEST_SECRET,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("ok 24", completed.stdout)


class Round3ServerGauntlet(unittest.TestCase):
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

    def _create_user(self, username="r3gteacher", display_name=None):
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

    def _login(self, username, password="SecurePass!23", client=None, next_url=None):
        client = client or self.client
        token = self._csrf(client)
        kwargs = {}
        if next_url is not None:
            kwargs["query_string"] = {"next": next_url}
        response = client.post(
            "/login",
            data={"csrf_token": token, "login": username, "password": password},
            **kwargs,
        )
        status = response.status_code
        location = response.headers.get("Location") or ""
        body = response.get_data(as_text=True)
        response.close()
        return client, status, location, body

    # --- CBG-SEC-158 merge_slashes 308 HTML on non-player routes ---

    def test_merge_slashes_is_disabled(self):
        self.assertFalse(self.app.url_map.merge_slashes)

    def test_non_player_double_slash_is_portal_404_not_werkzeug_308(self):
        for path in MERGE_SLASH_PORTAL_PATHS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotIn(response.status_code, {301, 302, 303, 307, 308}, path)
                self.assertEqual(response.status_code, 404, path)
                self.assertFalse(response.headers.get("Location"), path)
                body = response.get_data(as_text=True)
                self.assertNotIn("Redirecting...", body)
                self.assertNotIn("<title>Redirecting", body)
                self.assertIn("Teachers.games", body)
                self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
                _assert_portal_csp(self, response)
                _assert_no_disclosure(self, response, DEV_SECRET)
                response.close()

    def test_merge_slash_host_header_cannot_steer_location(self):
        for host in ("evil.example", "portal.classboardgames.com"):
            for path in ("/games//x", "/admin//users", "/dashboard//games"):
                with self.subTest(host=host, path=path):
                    response = self.client.get(
                        path,
                        headers={"Host": host},
                        base_url=f"https://{host}",
                    )
                    location = response.headers.get("Location") or ""
                    self.assertNotIn("evil.example", location.lower())
                    self.assertNotIn("evil.example", response.get_data(as_text=True).lower())
                    if location:
                        _assert_internal_location(self, location)
                    self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
                    response.close()

    def test_player_double_slash_stays_fail_closed(self):
        for path in (
            "/play-frame//missing",
            "/play-frame///missing",
            "/game-asset/missing//game.js",
            "/game-asset//missing/game.js",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                _assert_player_error_csp(self, response)
                _assert_no_disclosure(self, response, DEV_SECRET)
                response.close()

    def test_canonical_portal_routes_still_serve(self):
        login = self.client.get("/login")
        self.assertEqual(login.status_code, 200)
        self.assertIn(b"Teachers.games", login.data)
        login.close()
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        home.close()

    def test_absolute_redirect_location_is_forced_relative(self):
        from flask import redirect as flask_redirect

        def go(*args, **kwargs):
            return flask_redirect("https://evil.example/pwned")

        original = self.app.view_functions["public.home"]
        self.app.view_functions["public.home"] = go
        try:
            response = self.client.get("/")
            self.assertEqual(response.status_code, 302)
            location = response.headers.get("Location") or ""
            _assert_internal_location(self, location)
            self.assertEqual(location, "/pwned")
            self.assertNotIn("evil.example", location.lower())
            self.assertNotIn("Redirecting...", response.get_data(as_text=True))
            response.close()
        finally:
            self.app.view_functions["public.home"] = original

    def test_login_302_has_no_werkzeug_html(self):
        self._create_user("hostredir")
        _client, status, location, body = self._login("hostredir")
        self.assertEqual(status, 302)
        _assert_internal_location(self, location)
        self.assertTrue(location.endswith("/dashboard"), location)
        self.assertNotIn("Redirecting...", body)

    # --- CBG-SEC-159 leftover next encodings ---

    def test_leftover_dot_fragment_and_fullwidth_next_are_rejected(self):
        self._create_user("r3gnext")
        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            for candidate in UNSAFE_NEXT_R3:
                with self.subTest(helper=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)
            for candidate in SAFE_NEXT:
                with self.subTest(safe=candidate):
                    self.assertEqual(_safe_internal_next(candidate), candidate)

        for candidate in UNSAFE_NEXT_R3:
            with self.subTest(login=candidate):
                client = self.app.test_client()
                _client, status, location, body = self._login(
                    "r3gnext", client=client, next_url=candidate
                )
                self.assertEqual(status, 302)
                _assert_internal_location(self, location)
                self.assertTrue(location.endswith("/dashboard"), location)
                self.assertNotIn("evil.example", location.lower())
                self.assertNotIn("javascript:", location.lower())
                self.assertNotIn("Redirecting...", body)

        _client, status, location, _body = self._login(
            "r3gnext", client=self.app.test_client(), next_url="/dashboard/games"
        )
        self.assertEqual(status, 302)
        self.assertEqual(location, "/dashboard/games")

    # --- CBG-SEC-160 zlib / encoding leftovers ---

    def test_content_encoding_is_rejected_without_zlib_disclosure(self):
        for path in ("/login", "/register", "/forgot-password", "/explore"):
            for enc, data in (
                ("gzip", b"\x1f\x8b junk"),
                ("deflate", b"xxxx"),
                ("br", b"xxxx"),
                ("gzip", gzip.compress(b"a=1")),
            ):
                with self.subTest(path=path, enc=enc, n=len(data)):
                    response = self.client.post(
                        path,
                        data=data,
                        content_type="application/x-www-form-urlencoded",
                        headers={"Content-Encoding": enc},
                    )
                    self.assertEqual(response.status_code, 415, path)
                    _assert_no_disclosure(self, response, DEV_SECRET)
                    _assert_portal_csp(self, response)
                    self.assertIn("media type", response.get_data(as_text=True).lower())
                    response.close()

    def test_injected_zlib_on_download_and_thumb_is_generic_500(self):
        def boom(*args, **kwargs):
            raise zlib.error("Error -3 while decompressing data: leftover r3g")

        for name, path in (
            ("play_api.download_html", "/download/r3g-zlib.html"),
            ("play_api.game_thumb", "/game-thumb/r3g"),
            ("play_api.download_source", "/download/r3g-zlib.zip"),
        ):
            with self.subTest(view=name):
                original = self.app.view_functions[name]
                self.app.view_functions[name] = boom
                try:
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 500)
                    _assert_no_disclosure(self, response, DEV_SECRET)
                    _assert_portal_csp(self, response)
                    self.assertIn("Something went wrong", response.get_data(as_text=True))
                    response.close()
                finally:
                    self.app.view_functions[name] = original

    def test_unhandled_409_uses_portal_error_page(self):
        from flask import abort as flask_abort

        def conflict(*args, **kwargs):
            flask_abort(409, description="{{7*7}} SECRET leftover")

        original = self.app.view_functions["public.home"]
        self.app.view_functions["public.home"] = conflict
        try:
            response = self.client.get("/")
            self.assertEqual(response.status_code, 409)
            body = response.get_data(as_text=True)
            self.assertIn("Teachers.games", body)
            self.assertNotIn("Redirecting...", body)
            self.assertNotIn("<title>409 Conflict</title>", body)
            _assert_no_ssti(self, body)
            _assert_no_disclosure(self, response, DEV_SECRET)
            _assert_portal_csp(self, response)
            response.close()
        finally:
            self.app.view_functions["public.home"] = original

    # --- CBG-SEC-162 SSTI in new flash / error paths ---

    def test_ssti_in_new_flash_and_error_paths_is_not_executed(self):
        self._create_user("sstir3g", display_name=SSTI)
        _client, status, _location, _body = self._login("sstir3g")
        self.assertEqual(status, 302)
        dashboard = self.client.get("/dashboard")
        _assert_no_ssti(self, dashboard.get_data(as_text=True))
        dashboard.close()

        with self.client.session_transaction() as session:
            session["_flashes"] = [
                ("success", SSTI),
                ("error", "{{request.environ}}{% include 'errors/500.html' %}"),
            ]
        flashed = self.client.get("/dashboard")
        flash_body = flashed.get_data(as_text=True)
        self.assertIn("{{7*7}}", flash_body)
        _assert_no_ssti(self, flash_body)
        flashed.close()

        verify = self.client.get("/verify-email", query_string={"token": SSTI})
        _assert_no_ssti(self, verify.get_data(as_text=True))
        verify.close()

        guest = self.app.test_client()
        token = self._csrf(guest)
        register = guest.post(
            "/register",
            data={
                "csrf_token": token,
                "username": "sstir3greg",
                "email": "sstir3g@example.test",
                "display_name": SSTI,
                "password": "n",
                "password2": "n",
            },
        )
        reg_body = register.get_data(as_text=True)
        self.assertIn("{{7*7}}", reg_body)
        _assert_no_ssti(self, reg_body)
        register.close()

        encoded = self.client.post(
            "/login",
            data=b"xx",
            content_type="application/octet-stream",
        )
        self.assertIn(encoded.status_code, (400, 415))
        _assert_no_ssti(self, encoded.get_data(as_text=True))
        encoded.close()

        from flask import abort as flask_abort

        def bad(*args, **kwargs):
            flask_abort(400, description=SSTI)

        original = self.app.view_functions["public.home"]
        self.app.view_functions["public.home"] = bad
        try:
            response = self.client.get("/")
            self.assertEqual(response.status_code, 400)
            body = response.get_data(as_text=True)
            self.assertNotIn(SSTI, body)
            _assert_no_ssti(self, body)
            response.close()
        finally:
            self.app.view_functions["public.home"] = original

        for path in ("/games/{{7*7}}", "/games/%7B%7B7*7%7D%7D", "/no-such-r3g"):
            response = self.client.get(path)
            _assert_no_ssti(self, response.get_data(as_text=True))
            response.close()

        templates = ROOT / "app" / "templates"
        for path in templates.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("|safe", text.replace(" ", ""), msg=str(path))
            self.assertNotIn("autoescape false", text.lower(), msg=str(path))

    def test_iteration2_mutations_still_hold(self):
        """Iteration 2: extra encodings, methods, and Host/Location mutations."""
        self.assertFalse(self.app.url_map.merge_slashes)
        for path in (
            "/games///x",
            "/admin///users",
            "/download///no-such.zip",
            "/teachers///bob",
            "/games//x?q=<script>",
            "/games//x%22%3E%3Cscript%3E",
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotIn(response.status_code, {301, 302, 303, 307, 308}, path)
                body = response.get_data(as_text=True)
                self.assertNotIn("Redirecting...", body)
                self.assertNotIn("<script>", body)
                self.assertNotIn("evil.example", (response.headers.get("Location") or "").lower())
                _assert_no_disclosure(self, response, DEV_SECRET)
                response.close()

        head = self.client.head("/games//x")
        self.assertNotIn(head.status_code, {301, 302, 303, 307, 308})
        self.assertFalse(head.headers.get("Location"))
        head.close()

        posted = self.client.post("/games//x", data={"x": "1"})
        self.assertNotIn(posted.status_code, {301, 302, 303, 307, 308})
        _assert_no_disclosure(self, posted, DEV_SECRET)
        posted.close()

        with self.app.test_request_context("/"):
            from app.routes.auth import _safe_internal_next
            from flask import url_for

            fallback = url_for("dashboard.home")
            extra = (
                "/dashboard/games/././.",
                "/./dashboard",
                "/dashboard/games#//evil.example",
                "/dashboard/games#http://evil.example",
                "/\u29f9evil.example",
                "/\u27cbevil.example",
            )
            for candidate in extra:
                with self.subTest(extra=candidate):
                    self.assertEqual(_safe_internal_next(candidate), fallback)

    def test_iteration3_mutations_still_hold(self):
        """Iteration 3: further leftovers; no new confirmed findings."""
        identity = self.client.post(
            "/login",
            data={"csrf_token": self._csrf(), "login": "x", "password": "y"},
            content_type="application/x-www-form-urlencoded",
            headers={"Content-Encoding": "identity"},
        )
        self.assertNotEqual(identity.status_code, 500)
        _assert_no_disclosure(self, identity, DEV_SECRET)
        identity.close()

        play_enc = self.client.get(
            "/play-frame/missing",
            headers={"Content-Encoding": "gzip"},
        )
        self.assertGreaterEqual(play_enc.status_code, 400)
        self.assertNotIn(play_enc.status_code, {301, 302, 303, 307, 308})
        _assert_no_disclosure(self, play_enc, DEV_SECRET)
        play_enc.close()

        from app.factory import _relative_on_origin_location

        self.assertEqual(
            _relative_on_origin_location("https://evil.example/games/x"),
            "/games/x",
        )
        self.assertEqual(
            _relative_on_origin_location("//evil.example/dashboard"),
            "/dashboard",
        )
        self.assertIsNone(_relative_on_origin_location("javascript:alert(1)"))
        self.assertEqual(_relative_on_origin_location("/dashboard/games"), "/dashboard/games")

        factory_src = (ROOT / "app" / "factory.py").read_text(encoding="utf-8")
        self.assertIn('app.config["TESTING"] = False', factory_src)
        self.assertIn('app.config["PROPAGATE_EXCEPTIONS"] = False', factory_src)
        self.assertIn("merge_slashes = False", factory_src)
        self.assertIn("zlib.error", factory_src)


if __name__ == "__main__":
    unittest.main()
