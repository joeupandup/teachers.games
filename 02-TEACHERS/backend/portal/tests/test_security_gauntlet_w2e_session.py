"""Wave-2 Lane E: session cookies, fixation, replay, CSRF binding.

Prod cookie flags are asserted from Set-Cookie, not by reading config names.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.lesson_route_matrix import BOARD, BOARD_ORIGIN, BOARD_POSTS, PHASE5_ROUTES, PHONE_POSTS, RECORDS, SHARE_POSTS

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2e-session-secret-key-32chars!!")

PRODUCTION_PORTAL = "https://portal.classboardgames.com"
LEGACY_PORTAL = "https://classboardgames.com"
STAGING_PORTAL = "https://portal-staging.classboardgames.com"
STAGING_TERMINAL = "https://classboard-terminal-worker-staging.joeupandup.workers.dev"
TEST_SECRET = "w2e-session-secret-key-32chars!!"
HOST_PROD = "__Host-cbg_portal_session"
HOST_STAGING = "__Host-cbg_portal_staging"
LEGACY_COOKIE = "cbg_portal_session"
MUTATING = ("POST", "PUT", "PATCH", "DELETE")
PLAYER_PREFIXES = ("/play-frame", "/game-asset", "/static/", "/avatars/")


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "w2e.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": TEST_SECRET,
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "1",
        "SMTP_HOST": "smtp.test.local",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_FROM": "noreply@test.local",
        "SMTP_REQUIRE_STARTTLS": "1",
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


def _clean_subprocess_env(tmp, **overrides):
    env = {
        name: os.environ[name]
        for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
        if name in os.environ
    }
    env.update(
        {
            "PYTHONPATH": str(ROOT),
            "PYTHONPYCACHEPREFIX": str(Path(tmp) / "pycache"),
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "0",
            "FLASK_ENV": "",
            "CBG_ENVIRONMENT": "production",
            "SECRET_KEY": TEST_SECRET,
            "PUBLIC_BASE_URL": PRODUCTION_PORTAL,
            "PORTAL_ORIGIN": PRODUCTION_PORTAL,
            "SESSION_COOKIE_SECURE": "1",
            "BASE_PATH": "",
            "STORAGE_ROOT": str(Path(tmp) / "storage"),
            "DATABASE_PATH": str(Path(tmp) / "portal.sqlite3"),
            "DATABASE_URL": "",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
            "MAIL_ENABLED": "0",
            "TRUST_PROXY": "0",
            "TERMINAL_LAUNCH_ENABLED": "0",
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


def _run_prod(code, tmp, **overrides):
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        env=_clean_subprocess_env(tmp, **overrides),
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )


COOKIE_PROBE = (
    "import json; from app import create_app, config; "
    "app=create_app(); "
    "r=app.test_client().get('/login', base_url=config.PUBLIC_BASE_URL); "
    "print(json.dumps({"
    "'status': r.status_code, "
    "'cookie': r.headers.get('Set-Cookie') or '', "
    "'name': config.SESSION_COOKIE_NAME, "
    "'secure': bool(config.SESSION_COOKIE_SECURE), "
    "'dev': bool(config.IS_DEV), "
    "'secret': config.SECRET_KEY"
    "}))"
)


def _assert_host_session_cookie(test, cookie, name=HOST_PROD):
    test.assertTrue(cookie, "production must emit Set-Cookie")
    first = cookie.split(";", 1)[0]
    test.assertTrue(first.startswith(f"{name}="), first)
    test.assertFalse(first.startswith(f"{LEGACY_COOKIE}="), first)
    test.assertNotIn(f"; {LEGACY_COOKIE}=", cookie)
    test.assertIn("Secure", cookie)
    test.assertIn("HttpOnly", cookie)
    test.assertIn("Path=/", cookie)
    test.assertIn("SameSite=Lax", cookie)
    test.assertNotIn("Domain=", cookie)


class ProductionCookieFlagTests(unittest.TestCase):
    """CBG-SEC-028 / CBG-SEC-029: prod must not emit a non-__Host- session cookie."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_production_set_cookie_is_host_prefixed_secure_httponly_samesite(self):
        completed = _run_prod(COOKIE_PROBE, self.tmp.name)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertEqual(value["status"], 200)
        self.assertFalse(value["dev"])
        self.assertTrue(value["secure"])
        self.assertEqual(value["name"], HOST_PROD)
        _assert_host_session_cookie(self, value["cookie"])

    def test_legacy_production_set_cookie_is_host_prefixed(self):
        completed = _run_prod(
            COOKIE_PROBE,
            self.tmp.name,
            PUBLIC_BASE_URL="https://classboardgames.com/upload",
            PORTAL_ORIGIN=None,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertEqual(value["name"], HOST_PROD)
        _assert_host_session_cookie(self, value["cookie"])

    def test_production_cannot_disable_secure_or_host_prefix(self):
        for label, overrides in (
            ("secure_0", {"SESSION_COOKIE_SECURE": "0"}),
            ("secure_false", {"SESSION_COOKIE_SECURE": "false"}),
            ("secure_2", {"SESSION_COOKIE_SECURE": "2"}),
            ("secure_empty", {"SESSION_COOKIE_SECURE": ""}),
        ):
            with self.subTest(label=label):
                completed = _run_prod(COOKIE_PROBE, self.tmp.name, **overrides)
                if completed.returncode == 0:
                    value = json.loads(completed.stdout)
                    _assert_host_session_cookie(self, value["cookie"])
                    self.assertEqual(value["name"], HOST_PROD)
                    self.assertTrue(value["secure"])
                else:
                    self.assertEqual(completed.returncode, 2, completed.stderr)
                    self.assertNotIn(f"{LEGACY_COOKIE}=", completed.stdout)

    def test_dev_flag_on_production_origin_cannot_use_default_secret(self):
        completed = _run_prod(
            "from app import config",
            self.tmp.name,
            CBG_DEV="1",
            SECRET_KEY=None,
            SESSION_COOKIE_SECURE=None,
        )
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertNotIn("dev-only-change-me-classboard-games-portal", completed.stdout)

    def test_flask_env_development_on_production_origin_cannot_use_default_secret(self):
        completed = _run_prod(
            "from app import config",
            self.tmp.name,
            FLASK_ENV="development",
            SECRET_KEY=None,
            SESSION_COOKIE_SECURE=None,
        )
        self.assertEqual(completed.returncode, 2, completed.stderr)

    def test_loopback_http_dev_may_use_legacy_cookie_name(self):
        completed = _run_prod(
            COOKIE_PROBE,
            self.tmp.name,
            CBG_DEV="1",
            CBG_ENVIRONMENT="production",
            PUBLIC_BASE_URL="http://127.0.0.1:5050",
            PORTAL_ORIGIN=None,
            SESSION_COOKIE_SECURE="0",
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        value = json.loads(completed.stdout)
        self.assertTrue(value["dev"])
        self.assertEqual(value["name"], LEGACY_COOKIE)
        self.assertIn(f"{LEGACY_COOKIE}=", value["cookie"])
        self.assertNotIn("Domain=", value["cookie"])
        self.assertIn("HttpOnly", value["cookie"])
        self.assertIn("SameSite=Lax", value["cookie"])


class SessionReplayFixationTests(unittest.TestCase):
    """CBG-SEC-030: stolen cookies must not work after logout; login must rotate."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.cookie_name = self.app.config["SESSION_COOKIE_NAME"]

    def tearDown(self):
        self._tmp.cleanup()

    def _create_user(self, username, role="teacher", password="SecurePass!23"):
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
                    f"{username}@example.com",
                    hash_password(password),
                    username,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _login(self, username, client=None, password="SecurePass!23"):
        client = client or self.client
        response = client.post(
            "/login",
            data={
                "login": username,
                "password": password,
                "csrf_token": self._csrf(client),
            },
        )
        self.assertEqual(response.status_code, 302, response.data[:200])
        response.close()
        return client

    def _cookie_value(self, client):
        cookie = client.get_cookie(self.cookie_name)
        self.assertIsNotNone(cookie)
        return cookie.value

    def test_logout_revokes_stolen_session_cookie(self):
        self._create_user("replayvictim")
        browser = self._login("replayvictim", client=self.app.test_client())
        stolen = self._cookie_value(browser)
        with browser.session_transaction() as session:
            sid = session.get("sid")
            uid = session.get("uid")
        self.assertTrue(sid)
        self.assertTrue(uid)

        logout = browser.post("/logout", data={"csrf_token": self._csrf(browser)})
        self.assertEqual(logout.status_code, 302)
        logout.close()

        thief = self.app.test_client()
        thief.set_cookie(self.cookie_name, stolen)
        replay = thief.get("/dashboard")
        self.assertEqual(replay.status_code, 302)
        self.assertIn("/login", replay.headers.get("Location", ""))
        replay.close()

        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, "SELECT id FROM sessions WHERE id = ?", (sid,))
        self.assertIsNone(row)

    def test_native_logout_with_valid_token_after_expiry_or_revocation_redirects(self):
        from app.db import execute, fetchone, get_db

        self._create_user("nativeexpiry")
        for reason in ("expired", "revoked"):
            with self.subTest(reason=reason):
                browser = self._login("nativeexpiry", client=self.app.test_client())
                other = self._login("nativeexpiry", client=self.app.test_client())
                page = browser.get("/settings/security")
                self.assertEqual(page.status_code, 200)
                match = re.search(
                    r'<form class="header-menu-signout"[^>]*>.*?'
                    r'name="csrf_token" value="([^"]+)"',
                    page.get_data(as_text=True), re.S,
                )
                self.assertIsNotNone(match, "Use the actual rendered native sign-out form")
                token = match.group(1)
                page.close()
                stolen = self._cookie_value(browser)
                with browser.session_transaction() as session:
                    sid = session["sid"]
                    self.assertEqual(token, session["_csrf"])
                with other.session_transaction() as session:
                    other_sid = session["sid"]
                with get_db() as db:
                    if reason == "expired":
                        execute(db, "UPDATE sessions SET expires_at=? WHERE id=?",
                                ("2000-01-01T00:00:00+00:00", sid))
                    else:
                        execute(db, "DELETE FROM sessions WHERE id=?", (sid,))

                logout = browser.post("/logout", data={"csrf_token": token})
                self.assertEqual(logout.status_code, 302)
                home = browser.get(logout.headers["Location"])
                self.assertEqual(home.status_code, 200)
                self.assertIn("header-menu-signin", home.get_data(as_text=True))
                home.close()
                logout.close()
                with get_db() as db:
                    self.assertIsNone(fetchone(db, "SELECT id FROM sessions WHERE id=?", (sid,)))
                    self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id=?", (other_sid,)))
                thief = self.app.test_client()
                thief.set_cookie(self.cookie_name, stolen)
                replay = thief.get("/dashboard")
                self.assertEqual(replay.status_code, 302)
                self.assertIn("/login", replay.headers["Location"])
                replay.close()

    def test_expired_native_logout_still_rejects_unbound_csrf_before_clearing_session(self):
        from app.db import execute, fetchone, get_db

        self._create_user("expiredcsrf")
        browser = self._login("expiredcsrf", client=self.app.test_client())
        foreign_token = self._csrf(self.app.test_client())
        with browser.session_transaction() as session:
            sid, uid, valid_token = session["sid"], session["uid"], session["_csrf"]
        with get_db() as db:
            execute(db, "UPDATE sessions SET expires_at=? WHERE id=?",
                    ("2000-01-01T00:00:00+00:00", sid))
        for label, data in (("missing", {}), ("bogus", {"csrf_token": "bogus"}),
                            ("foreign", {"csrf_token": foreign_token})):
            with self.subTest(token=label):
                refused = browser.post("/logout", data=data,
                                       headers={"Origin": "https://evil.example.invalid"})
                self.assertEqual(refused.status_code, 400)
                refused.close()
                with browser.session_transaction() as session:
                    self.assertEqual((session.get("sid"), session.get("uid"), session.get("_csrf")),
                                     (sid, uid, valid_token))
                with get_db() as db:
                    self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id=?", (sid,)))
        accepted = browser.post("/logout", data={"csrf_token": valid_token})
        self.assertEqual(accepted.status_code, 302)
        accepted.close()

    def test_logout_does_not_revoke_a_different_browser_session(self):
        self._create_user("twodevice")
        first = self._login("twodevice", client=self.app.test_client())
        second = self._login("twodevice", client=self.app.test_client())
        first.post("/logout", data={"csrf_token": self._csrf(first)}).close()
        still = second.get("/dashboard")
        self.assertEqual(still.status_code, 200)
        still.close()

    def test_login_rotates_pre_auth_cookie_and_csrf(self):
        self._create_user("fixation")
        attacker = self.app.test_client()
        pre = attacker.get("/login")
        pre.close()
        pre_cookie = self._cookie_value(attacker)
        with attacker.session_transaction() as session:
            pre_csrf = session["_csrf"]

        victim = self.app.test_client()
        victim.set_cookie(self.cookie_name, pre_cookie)
        self._login("fixation", client=victim)
        post_cookie = self._cookie_value(victim)
        self.assertNotEqual(pre_cookie, post_cookie)

        leftover = attacker.get("/dashboard")
        self.assertEqual(leftover.status_code, 302)
        self.assertIn("/login", leftover.headers.get("Location", ""))
        leftover.close()

        after = victim.post(
            "/settings/profile",
            data={"display_name": "Nope", "bio": "x", "csrf_token": pre_csrf},
        )
        self.assertEqual(after.status_code, 400)
        after.close()

    def test_cookie_without_server_sid_cannot_authenticate(self):
        user = self._create_user("nosid")
        forged = self.app.test_client()
        with forged.session_transaction() as session:
            session["uid"] = int(user["id"])
            session["auth_v"] = 1
            session["_csrf"] = "not-bound"
        response = forged.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers.get("Location", ""))
        response.close()

    def test_expired_or_mismatched_sid_cannot_authenticate(self):
        from datetime import timedelta

        from app.db import execute, get_db
        from app.services.security import iso, utcnow

        self._create_user("sidmut")
        self._create_user("other")
        browser = self._login("sidmut", client=self.app.test_client())
        other = self._login("other", client=self.app.test_client())
        with browser.session_transaction() as session:
            sid = session["sid"]
            uid = session["uid"]
        with other.session_transaction() as session:
            other_sid = session["sid"]

        with get_db() as db:
            execute(
                db,
                "UPDATE sessions SET expires_at = ? WHERE id = ?",
                (iso(utcnow() - timedelta(seconds=1)), sid),
            )
        expired = browser.get("/dashboard")
        self.assertEqual(expired.status_code, 302)
        expired.close()

        swapped = self.app.test_client()
        with swapped.session_transaction() as session:
            session["uid"] = uid
            session["auth_v"] = 1
            session["sid"] = other_sid
        response = swapped.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers.get("Location", ""))
        response.close()

    def test_unprefixed_cookie_does_not_shadow_configured_session_name(self):
        self._create_user("shadow")
        real = self._login("shadow", client=self.app.test_client())
        good = self._cookie_value(real)
        if self.cookie_name != LEGACY_COOKIE:
            real.set_cookie(LEGACY_COOKIE, "attacker-shadow")
        mixed = self.app.test_client()
        mixed.set_cookie(LEGACY_COOKIE, "attacker-shadow")
        mixed.set_cookie(self.cookie_name, good)
        response = mixed.get("/dashboard")
        if self.cookie_name == LEGACY_COOKIE:
            self.assertIn(response.status_code, (200, 302))
        else:
            self.assertEqual(response.status_code, 200)
        response.close()

        only_shadow = self.app.test_client()
        only_shadow.set_cookie(LEGACY_COOKIE, good)
        if self.cookie_name != LEGACY_COOKIE:
            bounced = only_shadow.get("/dashboard")
            self.assertEqual(bounced.status_code, 302)
            self.assertIn("/login", bounced.headers.get("Location", ""))
            bounced.close()

    def test_password_change_revokes_other_session_and_rotates_csrf(self):
        self._create_user("pwchange")
        current_browser = self._login("pwchange", client=self.app.test_client())
        other = self._login("pwchange", client=self.app.test_client())
        old_csrf = self._csrf(current_browser)
        with current_browser.session_transaction() as session:
            old_sid = session["sid"]
        changed = current_browser.post(
            "/settings/security",
            data={
                "current_password": "SecurePass!23",
                "password": "NewerPass!2345",
                "password2": "NewerPass!2345",
                "csrf_token": old_csrf,
            },
        )
        self.assertEqual(changed.status_code, 302)
        changed.close()
        with current_browser.session_transaction() as session:
            self.assertNotEqual(session.get("_csrf"), old_csrf)
            self.assertNotEqual(session.get("sid"), old_sid)
        kept = current_browser.get("/dashboard")
        self.assertEqual(kept.status_code, 200)
        kept.close()
        rejected = other.get("/dashboard")
        self.assertEqual(rejected.status_code, 302)
        rejected.close()
        reuse = current_browser.post(
            "/settings/profile",
            data={"display_name": "X", "bio": "y", "csrf_token": old_csrf},
        )
        self.assertEqual(reuse.status_code, 400)
        reuse.close()


class CsrfGauntletTests(unittest.TestCase):
    """CBG-SEC-031 / CBG-SEC-032: every mutating portal route rejects unbound tokens."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _create_user(self, username, role="teacher"):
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
                    f"{username}@example.com",
                    hash_password("SecurePass!23"),
                    username,
                    role,
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _login(self, username, client=None):
        client = client or self.client
        response = client.post(
            "/login",
            data={
                "login": username,
                "password": "SecurePass!23",
                "csrf_token": self._csrf(client),
            },
        )
        response.close()
        return client

    def _concrete_path(self, rule):
        path = rule.rule
        path = path.replace("<int:user_id>", "1")
        path = path.replace("<int:game_id>", "1")
        path = path.replace("<int:report_id>", "1")
        path = re.sub(r"<[^:>]+:[^>]+>", "x", path)
        path = re.sub(r"<[^>]+>", "x", path)
        return path

    def _portal_mutating_rules(self):
        # The test holds its own media prefixes and exact anonymous board paths.
        # A wider application classifier cannot hide private routes from this check.
        rules = []
        for rule in self.app.url_map.iter_rules():
            methods = set(rule.methods or ())
            if not methods.intersection(MUTATING):
                continue
            if rule.endpoint == "static":
                continue
            path = self._concrete_path(rule)
            if path.startswith(PLAYER_PREFIXES) or path in BOARD_POSTS:
                continue
            rules.append((rule.endpoint, path, sorted(methods.intersection(MUTATING))))
        self.assertTrue(rules)
        return rules

    def test_every_state_changing_route_rejects_missing_csrf(self):
        seen = []
        for endpoint, path, methods in self._portal_mutating_rules():
            for method in methods:
                with self.subTest(endpoint=endpoint, path=path, method=method):
                    response = self.client.open(path, method=method, data={"title": "x"})
                    self.assertEqual(
                        response.status_code,
                        400,
                        f"{method} {path} ({endpoint}) returned {response.status_code}",
                    )
                    seen.append(f"{method} {path}")
                    response.close()
        self.assertGreaterEqual(len(seen), 12)
        for required in (
            "POST /dashboard/games/new",
            "POST /dashboard/games/1/remix-from",
            "POST /admin/games/1/status",
            "POST /admin/games/1/lesson-trust",
            "POST /api/lesson-library/search",
            "POST " + RECORDS + "/search",
            "POST " + RECORDS + "/preview",
            *("POST " + path for path in PHONE_POSTS | SHARE_POSTS),
            *("POST " + path for methods, _, path in PHASE5_ROUTES if "POST" in methods),
        ):
            self.assertIn(required, seen)

    def test_board_lesson_routes_are_exact_and_stateless(self):
        from flask.sessions import SecureCookieSessionInterface

        self._create_user("boardcookie")
        self._login("boardcookie")
        self.assertIsNotNone(self.client.get_cookie(self.app.config["SESSION_COOKIE_NAME"]))
        self.app.config.update(LESSON_BOARD_LIVE=False, LESSON_BOARD_SEARCH_LIVE=False, LESSON_CODE_SHARE=False)
        self.assertEqual({rule.rule for rule in self.app.url_map.iter_rules()
                          if rule.rule.startswith(BOARD)}, set(BOARD_POSTS))

        headers = {"Origin": BOARD_ORIGIN}
        with mock.patch.object(SecureCookieSessionInterface, "open_session", side_effect=AssertionError), \
                mock.patch.object(SecureCookieSessionInterface, "save_session", side_effect=AssertionError):
            for path in BOARD_POSTS:
                lookup = path == BOARD + "lesson-codes/lookup"
                request = {"headers": headers}
                if lookup:
                    request.update(data=json.dumps({"share": "tg." + "a" * 22, "token": None}),
                                   content_type="text/plain; charset=utf-8")
                with self.subTest(path=path), self.client.post(path, **request) as response:
                    self.assertEqual(response.status_code, 404 if lookup else 503)
                    if lookup:
                        self.assertEqual(response.data, b"")
                    else:
                        self.assertEqual(response.headers["Retry-After"], "30")
                    self.assertEqual(response.headers["Access-Control-Allow-Origin"], BOARD_ORIGIN)
                    self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
                    self.assertNotIn("Set-Cookie", response.headers)
                with self.client.options(path, headers=headers) as preflight:
                    self.assertEqual(preflight.status_code, 405)
            self.app.config["LESSON_BOARD_LIVE"] = True
            with self.client.post(BOARD + "pairings", data="{}", headers=headers,
                                  content_type="text/plain; charset=utf-8") as created:
                self.assertEqual(created.status_code, 200)
                self.assertIn("pair", created.json)
                self.assertNotIn("Set-Cookie", created.headers)

        with self.client.post(BOARD + "pairings/extra", headers=headers) as unexpected:
            self.assertEqual(unexpected.status_code, 400)
            self.assertNotIn("Access-Control-Allow-Origin", unexpected.headers)
        for origin in (None, "https://untrusted.example.invalid"):
            request_headers = {"Origin": origin} if origin else {}
            with self.client.post(BOARD + "pairings", headers=request_headers) as refused:
                self.assertEqual(refused.status_code, 403)
                self.assertNotIn("Access-Control-Allow-Origin", refused.headers)
                self.assertNotIn("Set-Cookie", refused.headers)

    def test_login_logout_register_and_reset_reject_csrf_mutations(self):
        self._create_user("csrfuser")
        cases = []

        anon = self.app.test_client()
        cases.append(("login-missing", anon.post("/login", data={"login": "csrfuser", "password": "SecurePass!23"})))

        anon = self.app.test_client()
        token = self._csrf(anon)
        cases.append(
            (
                "login-query",
                anon.post(
                    "/login",
                    query_string={"csrf_token": token},
                    data={"login": "csrfuser", "password": "SecurePass!23"},
                ),
            )
        )

        other = self.app.test_client()
        foreign = self._csrf(other)
        victim = self.app.test_client()
        self._csrf(victim)
        cases.append(
            (
                "login-foreign",
                victim.post(
                    "/login",
                    data={"login": "csrfuser", "password": "SecurePass!23", "csrf_token": foreign},
                ),
            )
        )

        logged = self._login("csrfuser", client=self.app.test_client())
        cases.append(("logout-missing", logged.post("/logout")))
        cases.append(("logout-get", logged.get("/logout")))

        for label, response in cases:
            with self.subTest(label=label):
                if label == "logout-get":
                    self.assertIn(response.status_code, (400, 405))
                else:
                    self.assertEqual(response.status_code, 400, label)
            response.close()

        logged = self._login("csrfuser", client=self.app.test_client())
        still = logged.get("/dashboard")
        self.assertEqual(still.status_code, 200)
        still.close()

    def test_mutating_methods_without_csrf_are_rejected_not_skipped(self):
        self._create_user("putuser")
        client = self._login("putuser", client=self.app.test_client())
        for method in ("PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                response = client.open("/settings/profile", method=method, data={"display_name": "x"})
                self.assertEqual(response.status_code, 400)
                response.close()

    def test_double_submit_cookie_is_not_accepted_as_csrf(self):
        self._create_user("doublesubmit")
        client = self.app.test_client()
        self._csrf(client)
        client.set_cookie("csrf_token", "cookie-csrf")
        response = client.post(
            "/login",
            data={"login": "doublesubmit", "password": "SecurePass!23", "csrf_token": "cookie-csrf"},
        )
        self.assertEqual(response.status_code, 400)
        response.close()

    def test_json_body_csrf_field_is_not_enough_without_header_or_form(self):
        self._create_user("jsoncsrf")
        client = self.app.test_client()
        token = self._csrf(client)
        response = client.post(
            "/login",
            json={"login": "jsoncsrf", "password": "SecurePass!23", "csrf_token": token},
        )
        self.assertEqual(response.status_code, 400)
        response.close()

    def test_header_csrf_is_bound_to_the_session(self):
        self._create_user("headercsrf")
        client = self.app.test_client()
        token = self._csrf(client)
        response = client.post(
            "/login",
            data={"login": "headercsrf", "password": "SecurePass!23"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 302)
        response.close()

        other = self.app.test_client()
        self._csrf(other)
        stolen = other.post(
            "/login",
            data={"login": "headercsrf", "password": "SecurePass!23"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(stolen.status_code, 400)
        stolen.close()

    def test_player_surfaces_do_not_set_portal_session_cookie(self):
        for path in ("/play-frame/missing-game", "/play-frame/missing-game/_lesson/1",
                     "/game-asset/missing-game/_lesson/1/index.html"):
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("Set-Cookie", response.headers)
        posted = self.client.post("/play-frame/missing-game", data={"csrf_token": "x"})
        self.assertNotIn("Set-Cookie", posted.headers)
        posted.close()


class StagingCookieRegressionTests(unittest.TestCase):
    def test_staging_set_cookie_stays_host_prefixed(self):
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run_prod(
                "from app import create_app; r=create_app().test_client().get('/'); "
                "print(r.headers.get('Set-Cookie',''))",
                tmp,
                CBG_ENVIRONMENT="staging",
                PUBLIC_BASE_URL=STAGING_PORTAL,
                PORTAL_ORIGIN=STAGING_PORTAL,
                PORTAL_RELEASE="w2e-staging-cookie-test",
                TERMINAL_ORIGIN=STAGING_TERMINAL,
                SESSION_COOKIE_SECURE="1",
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        cookie = completed.stdout.strip()
        self.assertIn(f"{HOST_STAGING}=", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Path=/", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Domain=", cookie)
        self.assertNotIn(HOST_PROD + "=", cookie)


if __name__ == "__main__":
    unittest.main()
