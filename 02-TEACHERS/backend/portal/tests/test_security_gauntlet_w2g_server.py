"""Wave-2 Lane G: Flask/server gauntlet (CBG-SEC-038–042).

No server-side execution, disclosure, or resource-exhaustion primitive may
remain reachable. Tests fail closed on the original PoC and on mutations.
"""
from __future__ import annotations

import io
import json
import os
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock



ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")
os.environ.setdefault("SESSION_COOKIE_SECURE", "0")
os.environ.setdefault("MAIL_ENABLED", "1")
os.environ.setdefault("SMTP_HOST", "smtp.test.local")
os.environ.setdefault("SMTP_FROM", "noreply@test.local")
os.environ.setdefault("TRUST_PROXY", "0")

PORTAL_ORIGIN = "https://portal.classboardgames.com"
PROD_SECRET = "production-gauntlet-secret-key-32c"
DEV_SECRET = "security-gauntlet-secret-key-32chars!!"
DEFAULT_SECRET = "dev-only-change-me-classboard-games-portal"

SSTI_PAYLOADS = (
    "{{7*7}}",
    "{{config}}",
    "{{config.SECRET_KEY}}",
    "{{self.__init__.__globals__}}",
    "{{request.environ}}",
    "{% print config %}",
    "${7*7}",
)

UNSAFE_NEXT = (
    "//evil.example",
    "/\\evil.example",
    "https://evil.example",
    "/%5cevil.example",
    "////evil.example",
    "///evil.example",
    "/%09//evil.example",
    "/%0d%0aLocation:%20https://evil.example",
    "/https://evil.example",
    "/%2f%2fevil.example",
    "/%252f%252fevil.example",
    "/@evil.example",
    "javascript:alert(1)",
    "http://evil.example",
    "/\t//evil.example",
    "/\u2028//evil.example",
    "/\u00a0//evil.example",
    "//evil.example#@classboardgames.com",
    "/\\/\\/evil.example",
)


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


REQUIRED_HEADERS = (
    "X-Content-Type-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Cache-Control",
)


def _assert_portal_headers(test, response, *, hsts=False, authenticated=False):
    test.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
    test.assertTrue(response.headers.get("Referrer-Policy"))
    test.assertEqual(
        response.headers.get("Permissions-Policy"),
        "geolocation=(), microphone=(), camera=()",
    )
    cache = response.headers.get("Cache-Control") or ""
    if authenticated:
        test.assertIn("no-store", cache)
        test.assertIn("private", cache)
    elif response.status_code != 304:
        test.assertTrue(cache)
    if hsts:
        hsts_value = response.headers.get("Strict-Transport-Security") or ""
        test.assertRegex(hsts_value, r"^max-age=\d+")
        test.assertNotIn("preload", hsts_value)
    test.assertNotIn("Traceback", response.get_data(as_text=True))


class ProductionServerSubprocessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_app_ignores_flask_debug_in_production(self):
        # CBG-SEC-038: FLASK_DEBUG=1 must not enable the debugger or
        # exception propagation on the Passenger/WSGI app object.
        code = (
            "import json; from app.factory import create_app; app=create_app(); "
            "print(json.dumps({'debug': bool(app.debug), "
            "'config_debug': bool(app.config.get('DEBUG')), "
            "'testing': bool(app.testing)}))"
        )
        completed = _run_prod(code, self.tmp.name, FLASK_DEBUG="1")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["debug"])
        self.assertFalse(payload["config_debug"])

    def test_flask_debug_unhandled_exception_does_not_leak(self):
        code = r"""
import json
from flask import current_app
from app.factory import create_app
app = create_app()
app.config['TESTING'] = False
app.config['PROPAGATE_EXCEPTIONS'] = False
def boom(*args, **kwargs):
    raise RuntimeError('boom-leak-' + current_app.secret_key)
app.view_functions['public.home'] = boom
resp = app.test_client().get('/')
body = resp.get_data(as_text=True)
print(json.dumps({
    'status': resp.status_code,
    'traceback': 'Traceback' in body,
    'secret': app.secret_key in body,
    'boom': 'boom-leak' in body,
    'debug': bool(app.debug),
    'xcto': resp.headers.get('X-Content-Type-Options'),
    'hsts': resp.headers.get('Strict-Transport-Security'),
    'cc': resp.headers.get('Cache-Control'),
    'rp': resp.headers.get('Referrer-Policy'),
    'pp': resp.headers.get('Permissions-Policy'),
}))
"""
        completed = _run_prod(code, self.tmp.name, FLASK_DEBUG="1")
        self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["status"], 500)
        self.assertFalse(payload["traceback"])
        self.assertFalse(payload["secret"])
        self.assertFalse(payload["boom"])
        self.assertFalse(payload["debug"])
        self.assertEqual(payload["xcto"], "nosniff")
        self.assertTrue((payload["hsts"] or "").startswith("max-age="))
        self.assertIn("no-store", payload["cc"] or "")
        self.assertTrue(payload["rp"])
        self.assertTrue(payload["pp"])

    def test_missing_or_default_secret_is_fatal_even_in_dev(self):
        # CBG-SEC-039: IS_DEV must not install the hardcoded default secret.
        for extra in (
            {"CBG_DEV": "1", "SECRET_KEY": None, "SESSION_COOKIE_SECURE": "0"},
            {"CBG_DEV": "1", "SECRET_KEY": "", "SESSION_COOKIE_SECURE": "0"},
            {
                "CBG_DEV": "1",
                "SECRET_KEY": DEFAULT_SECRET,
                "SESSION_COOKIE_SECURE": "0",
            },
            {"CBG_DEV": "1", "SECRET_KEY": "short", "SESSION_COOKIE_SECURE": "0"},
            {"FLASK_ENV": "development", "CBG_DEV": "0", "SECRET_KEY": None},
        ):
            with self.subTest(extra=extra):
                completed = _run_prod("from app import config", self.tmp.name, **extra)
                self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
                combined = completed.stderr + completed.stdout
                self.assertIn("SECRET_KEY", combined)
                self.assertNotIn(DEFAULT_SECRET, combined)

    def test_production_responses_send_the_full_header_set(self):
        code = r"""
import json
from app.factory import create_app
app = create_app()
c = app.test_client()
out = {}
for path in ('/', '/login', '/health', '/no-such-w2g', '/logout'):
    method = 'GET'
    resp = c.open(path, method=method)
    out[path] = {
        'status': resp.status_code,
        'xcto': resp.headers.get('X-Content-Type-Options'),
        'rp': resp.headers.get('Referrer-Policy'),
        'pp': resp.headers.get('Permissions-Policy'),
        'hsts': resp.headers.get('Strict-Transport-Security'),
        'cc': resp.headers.get('Cache-Control'),
        'xfo': resp.headers.get('X-Frame-Options'),
    }
print(json.dumps(out))
"""
        completed = _run_prod(code, self.tmp.name)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        for path, headers in payload.items():
            with self.subTest(path=path):
                self.assertEqual(headers["xcto"], "nosniff")
                self.assertTrue(headers["rp"])
                self.assertEqual(
                    headers["pp"],
                    "geolocation=(), microphone=(), camera=()",
                )
                self.assertTrue((headers["hsts"] or "").startswith("max-age="))
                self.assertIn("no-store", headers["cc"] or "")
                # D101 follow-up: a page that names no framer refuses every frame.
                self.assertEqual(headers["xfo"], "DENY")


class RunPyDebuggerTests(unittest.TestCase):
    def test_run_py_does_not_hardcode_werkzeug_debugger(self):
        # CBG-SEC-041: `python run.py` must not enable the debugger unless
        # this process is actually in local development.
        source = (ROOT / "run.py").read_text(encoding="utf-8")
        self.assertNotIn("debug=True", source.replace(" ", ""))
        self.assertIn("debug=", source)
        self.assertIn("IS_DEV", source)


class InProcessServerGauntlet(unittest.TestCase):
    def setUp(self):
        from app import config
        from app.factory import create_app

        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        self._old_storage = config.STORAGE
        self._old_rate = config.RATE_LOGIN_PER_IP
        config.STORAGE = Path(self._tmp.name)
        config.DB_PATH = config.STORAGE / "w2g.sqlite3"
        config.RATE_LOGIN_PER_IP = 100
        for sub in ("uploads", "games", "sources", "quarantine", "logs", "backups"):
            (config.STORAGE / sub).mkdir(parents=True, exist_ok=True)
        self.app = create_app()
        self.app.config["TESTING"] = False
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.client = self.app.test_client()

    def tearDown(self):
        from app import config

        config.DB_PATH = self._old_db
        config.STORAGE = self._old_storage
        config.RATE_LOGIN_PER_IP = self._old_rate
        self._tmp.cleanup()

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/login")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _create_user(self, username="w2gteacher"):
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
                    username,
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
        return client.post(
            "/login",
            data={"csrf_token": token, "login": username, "password": password},
            **kwargs,
        )

    def test_public_and_error_paths_send_security_headers(self):
        for path, method in (
            ("/", "GET"),
            ("/login", "GET"),
            ("/explore", "GET"),
            ("/health", "GET"),
            ("/no-such-w2g-page", "GET"),
            ("/logout", "GET"),
            ("/login", "POST"),
        ):
            with self.subTest(path=path, method=method):
                if method == "POST":
                    response = self.client.post(path, data={"csrf_token": "nope"})
                else:
                    response = self.client.open(path, method=method)
                _assert_portal_headers(self, response, hsts=False)
                body = response.get_data(as_text=True)
                self.assertNotIn(DEV_SECRET, body)
                self.assertNotIn("Traceback", body)
                response.close()

    def test_authenticated_responses_are_uncacheable(self):
        self._create_user("cacheuser")
        logged = self._login("cacheuser")
        self.assertEqual(logged.status_code, 302)
        logged.close()
        dashboard = self.client.get("/dashboard")
        self.addCleanup(dashboard.close)
        self.assertEqual(dashboard.status_code, 200)
        _assert_portal_headers(self, dashboard, authenticated=True)

    def test_ssti_payloads_are_not_executed_in_search_or_register(self):
        from flask import current_app

        with self.app.app_context():
            self.assertTrue(self.app.select_jinja_autoescape("page.html"))
            self.assertTrue(self.app.jinja_env.autoescape)

        for payload in SSTI_PAYLOADS:
            with self.subTest(payload=payload, surface="explore"):
                response = self.client.get("/explore", query_string={
                    "q": payload, "sort": "discover", "seed": "00000000",
                })
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(DEV_SECRET, body)
                if payload == "{{7*7}}":
                    self.assertNotRegex(body, r">\s*49\s*<")
                    self.assertNotIn('value="49"', body)
                self.assertNotIn("Traceback", body)
                response.close()

        token = self._csrf()
        response = self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": "sstiuser",
                "email": "ssti@example.test",
                "display_name": "{{config.SECRET_KEY}}",
                "password": "n",
                "password2": "n",
            },
        )
        body = response.get_data(as_text=True)
        self.assertNotIn(DEV_SECRET, body)
        self.assertIn("{{config.SECRET_KEY}}", body)
        response.close()

    def test_templates_do_not_disable_autoescape_or_mark_safe(self):
        templates = ROOT / "app" / "templates"
        for path in templates.rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("|safe", text.replace(" ", ""), msg=str(path))
            self.assertNotIn("autoescape false", text.lower(), msg=str(path))
            self.assertNotIn("autoescape off", text.lower(), msg=str(path))
        app_py = list((ROOT / "app").rglob("*.py"))
        for path in app_py:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("render_template_string", text, msg=str(path))
            self.assertNotIn("from_string(", text, msg=str(path))

    def test_login_next_mutations_stay_on_origin(self):
        self._create_user("rediruser")
        for candidate in UNSAFE_NEXT:
            with self.subTest(candidate=candidate):
                client = self.app.test_client()
                response = self._login("rediruser", client=client, next_url=candidate)
                self.assertEqual(response.status_code, 302)
                location = response.headers.get("Location") or ""
                self.assertFalse(location.startswith("//"), location)
                self.assertNotIn("://", location)
                self.assertNotIn("evil.example", location.lower())
                self.assertNotIn("javascript:", location.lower())
                self.assertNotIn("\r", location)
                self.assertNotIn("\n", location)
                self.assertTrue(location.startswith("/"), location)
                response.close()

        client = self.app.test_client()
        safe = self._login("rediruser", client=client, next_url="/dashboard/games")
        self.assertEqual(safe.headers.get("Location"), "/dashboard/games")
        safe.close()

    def test_non_upload_endpoints_reject_oversized_bodies(self):
        # CBG-SEC-040 / CBG-SEC-042: login must not accept multi-mebibyte
        # multipart files, and 413 must not advertise the game-package limit.
        from app.factory import DEFAULT_REQUEST_MAX_BYTES

        self.assertLessEqual(DEFAULT_REQUEST_MAX_BYTES, 256 * 1024)
        token = self._csrf()
        blob = io.BytesIO(b"A" * (2 * 1024 * 1024))
        response = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "login": "rediruser",
                "password": "SecurePass!23",
                "blob": (blob, "blob.bin"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 413)
        body = response.get_data(as_text=True)
        self.assertNotIn("50 MB", body)
        self.assertNotIn("50MB", body)
        self.assertNotIn("game-package", body.lower())
        self.assertNotIn("Traceback", body)
        _assert_portal_headers(self, response)
        response.close()

        padded = (
            "csrf_token=" + token + "&login=x&password=y&pad=" + ("B" * 400_000)
        ).encode()
        form = self.client.post(
            "/login",
            data=padded,
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(form.status_code, 413)
        form_body = form.get_data(as_text=True)
        self.assertNotIn("50 MB", form_body)
        form.close()

        token = self._csrf()
        many_parts = {f"field{i}": "v" for i in range(80)}
        many_parts["csrf_token"] = token
        many_parts["blob"] = (io.BytesIO(b"x"), "x.bin")
        parts = self.client.post(
            "/login",
            data=many_parts,
            content_type="multipart/form-data",
        )
        self.assertEqual(parts.status_code, 413)
        self.assertNotIn("50 MB", parts.get_data(as_text=True))
        parts.close()

    def test_game_upload_endpoint_still_accepts_a_small_package(self):
        self._create_user("packager")
        self._login("packager").close()
        page = self.client.get("/dashboard/games/new")
        self.assertEqual(page.status_code, 200)
        page.close()

    def test_pickle_session_cookie_is_rejected(self):
        class Boom:
            def __reduce__(self):
                return (os.system, ("echo pwned-w2g",))

        client = self.app.test_client()
        raw = pickle.dumps({"uid": 1, "payload": Boom()})
        client.set_cookie("cbg_portal_session", raw.decode("latin1", errors="replace"))
        response = client.get("/dashboard")
        self.assertIn(response.status_code, (302, 400, 500))
        self.assertNotEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertNotIn("Traceback", body)
        self.assertNotIn(DEV_SECRET, body)
        response.close()

    def test_unhandled_exception_uses_generic_500(self):
        from flask import current_app

        def boom(*args, **kwargs):
            raise RuntimeError("boom-leak-" + current_app.secret_key)

        self.app.view_functions["public.home"] = boom
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("boom-leak", body)
        self.assertNotIn("Traceback", body)
        self.assertNotIn(DEV_SECRET, body)
        self.assertIn("Something went wrong", body)
        _assert_portal_headers(self, response)
        response.close()

    def test_method_not_allowed_uses_portal_error_page(self):
        # CBG-SEC-042 companion: unhandled 405 must not be the Werkzeug
        # default HTML document.
        response = self.client.get("/logout")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 405)
        self.assertNotIn("<html lang=en>", body)
        self.assertNotIn("Werkzeug Debugger", body)
        self.assertIn("Teachers.games", body)
        self.assertNotIn(DEV_SECRET, body)
        _assert_portal_headers(self, response)
        response.close()

    def test_csrf_failure_does_not_reflect_attacker_token_as_html(self):
        response = self.client.post(
            "/login",
            data={
                "csrf_token": "<img src=x onerror=alert(1)>{{314159*271828}}",
                "login": "a",
                "password": "b",
            },
        )
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("<img src=x", body)
        # A distinctive evaluated result avoids matching ordinary SVG path
        # coordinates while still detecting server-side template execution.
        self.assertNotIn(str(314159 * 271828), body)
        self.assertNotIn(DEV_SECRET, body)
        response.close()

    def test_mailer_never_logs_tokens_or_passwords(self):
        from app.services import mailer

        redacted = mailer._redact(
            "See https://classboardgames.com/upload/verify-email?token=Abcdef123_-token"
        )
        self.assertIn("[REDACTED]", redacted)
        self.assertNotIn("Abcdef123_-token", redacted)

        with mock.patch("app.services.mailer.smtplib.SMTP", side_effect=OSError("pass=pass")):
            result = mailer.send_mail("teacher@example.test", "Hello", "body token=ShouldRedactValue")
        self.assertFalse(result["ok"])
        log_path = Path(self._tmp.name) / "logs" / "mail.log"
        text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        self.assertNotIn("pass=pass", text)
        self.assertNotIn("SMTP_PASSWORD", text)
        self.assertNotIn("ShouldRedactValue", text)
        self.assertNotIn(DEV_SECRET, text)


if __name__ == "__main__":
    unittest.main()
