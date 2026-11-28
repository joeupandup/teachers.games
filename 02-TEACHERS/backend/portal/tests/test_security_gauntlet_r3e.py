"""Wave-2 Round-3 Lane E: leftover CSRF encodings, BASE_PATH prefixes,
mixed-case PLAY-FRAME cookies, login sid races, Set-Cookie2.

IDs: CBG-SEC-148 … CBG-SEC-152. Round-1 028–032 and round-2 088–092 stay
in w2e_session / r2e and are not re-reported here.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2e-r3-session-secret-key-32ch!!")

PRODUCTION_PORTAL = "https://portal.classboardgames.com"
TEST_SECRET = "w2e-r3-session-secret-key-32ch!!"
HOST_PROD = "__Host-cbg_portal_session"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare" / "player-worker.js"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r3e.sqlite3"),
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


class _AppCase(unittest.TestCase):
    extra_env = {}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name, **self.extra_env)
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

    def _csrf(self, client=None, path="/"):
        client = client or self.client
        response = client.get(path)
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

    def _set_cookies(self, resp):
        return resp.headers.getlist("Set-Cookie")

    def _get_pathinfo(self, client, path):
        return client.get("/", environ_overrides={"PATH_INFO": path, "SCRIPT_NAME": ""})

    def _assert_no_session_cookie(self, response, path=""):
        self.assertFalse(self._set_cookies(response), path)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertFalse(response.headers.getlist("Set-Cookie2"))


class CsrfLeftoverEncodingTests(_AppCase):
    """CBG-SEC-148: leftover CSRF encodings must 400, never 500, never bind."""

    def setUp(self):
        super().setUp()

        @self.app.route("/r3e-boom", methods=["POST"])
        def r3e_boom():
            raise RuntimeError("boom-leak-" + self.app.config["SECRET_KEY"])

        self._create_user("csrfenc")
        self.browser = self._login("csrfenc", client=self.app.test_client())
        with self.browser.session_transaction() as session:
            self.token = session["_csrf"]

    def _post_profile(self, token, **kwargs):
        data = {"display_name": "Nope", "bio": "x"}
        if token is not None:
            data["csrf_token"] = token
        return self.browser.post("/settings/profile", data=data, **kwargs)

    def test_leftover_encodings_are_400_not_500_and_do_not_leak(self):
        secret = self.app.config["SECRET_KEY"]
        with self.browser.session_transaction() as session:
            sid = session["sid"]
        cases = (
            ("zwsp", "\u200b" + self.token),
            ("zwnj", self.token + "\u200c"),
            ("wordjoiner", self.token + "\u2060"),
            ("nbsp", "\u00a0" + self.token),
            ("tab", "\t" + self.token),
            ("cr", self.token + "\r"),
            ("bidi", "\u2066" + self.token + "\u2069"),
            ("quoted", '"' + self.token + '"'),
            ("plus_for_dash", self.token.replace("-", "+", 1) if "-" in self.token else self.token + "+"),
            ("percent_bom", None),
        )
        for label, value in cases:
            with self.subTest(label=label):
                if label == "percent_bom":
                    response = self.browser.open(
                        "/settings/profile",
                        method="POST",
                        data=f"display_name=Nope&bio=x&csrf_token=%EF%BB%BF{self.token}",
                        content_type="application/x-www-form-urlencoded",
                    )
                else:
                    response = self._post_profile(value)
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 400, label)
                self.assertNotIn(secret, body)
                self.assertNotIn("Traceback", body)
                self.assertNotIn("TypeError", body)
                self.assertNotIn(self.token, body)
                self.assertNotIn(sid, body)
                response.close()

    def test_exotic_form_charsets_do_not_bind_the_ascii_token(self):
        raw = ("display_name=Nope&bio=x&csrf_token=" + self.token).encode("ascii")
        for charset in (
            "utf-7",
            "utf-16",
            "utf-16le",
            "utf-16be",
            "utf-32",
            "ibm037",
            "hz-gb-2312",
            "x-user-defined",
        ):
            with self.subTest(charset=charset):
                response = self.browser.open(
                    "/settings/profile",
                    method="POST",
                    data=raw,
                    content_type=f"application/x-www-form-urlencoded; charset={charset}",
                )
                self.assertEqual(response.status_code, 400, charset)
                self.assertNotIn("Traceback", response.get_data(as_text=True))
                response.close()

    def test_utf8_charset_and_urlsafe_percent_encoding_still_bind(self):
        encoded = quote(self.token, safe="")
        response = self.browser.open(
            "/settings/profile",
            method="POST",
            data=f"display_name=Bound&bio=ok&csrf_token={encoded}",
            content_type="application/x-www-form-urlencoded; charset=utf-8",
        )
        self.assertEqual(response.status_code, 302)
        response.close()

        quoted = self.browser.open(
            "/settings/profile",
            method="POST",
            data=f"display_name=Bound2&bio=ok&csrf_token={self.token}",
            content_type='application/x-www-form-urlencoded; charset="UTF-8"',
        )
        self.assertEqual(quoted.status_code, 302)
        quoted.close()

    def test_header_leftover_encoding_does_not_bind(self):
        response = self.browser.post(
            "/settings/profile",
            data={"display_name": "Nope", "bio": "x"},
            headers={"X-CSRF-Token": "\ufeff" + self.token},
        )
        self.assertEqual(response.status_code, 400)
        response.close()

    def test_500_after_valid_csrf_still_hides_secret(self):
        response = self.browser.post("/r3e-boom", data={"csrf_token": self.token})
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(self.app.config["SECRET_KEY"], body)
        self.assertNotIn("Traceback", body)
        response.close()


class BasePathMorePrefixTests(unittest.TestCase):
    """CBG-SEC-149: extra BASE_PATH prefixes and invalid prefix spellings."""

    def _make(self, **extra):
        tmp = tempfile.TemporaryDirectory()
        _fresh_env(tmp.name, **extra)
        from app import create_app

        app = create_app()
        app.config["TESTING"] = True
        return tmp, app

    def _create_user(self, username):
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
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login_prefixed(self, app, prefix, username):
        client = app.test_client()
        home = client.get(prefix + "/")
        home.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        login = client.post(
            prefix + "/login",
            data={"login": username, "password": "SecurePass!23", "csrf_token": token},
        )
        self.assertEqual(login.status_code, 302, login.data[:200])
        login.close()
        return client

    def test_portal_and_classboard_prefixes_keep_player_cookieless(self):
        for prefix in ("/portal", "/classboard", "/u"):
            with self.subTest(prefix=prefix):
                tmp, app = self._make(BASE_PATH=prefix)
                try:
                    from app.routes.api_play import player_session_blocked, player_surface_kind

                    self.assertEqual(player_surface_kind(f"{prefix}/play-frame/x"), "frame")
                    self.assertTrue(player_session_blocked(f"{prefix}/play-frame/x"))
                    self.assertTrue(player_session_blocked(f"{prefix}/./play-frame/x"))
                    self.assertTrue(player_session_blocked(f"{prefix}/foo/../play-frame/x"))
                    self.assertEqual(player_surface_kind(f"{prefix}/./play-frame/x"), "")
                    with app.app_context():
                        self._create_user("pfxuser")
                    browser = self._login_prefixed(app, prefix, "pfxuser")
                    for path in (
                        f"{prefix}/play-frame/missing-game",
                        f"{prefix}/./play-frame/missing-game",
                        f"{prefix}/foo/../play-frame/missing-game",
                        f"{prefix}/pLaY-fRaMe/missing-game",
                    ):
                        response = browser.get(
                            "/",
                            environ_overrides={"PATH_INFO": path, "SCRIPT_NAME": ""},
                        )
                        self.assertFalse(response.headers.getlist("Set-Cookie"), path)
                        self.assertNotIn("Set-Cookie", response.headers)
                        response.close()
                finally:
                    tmp.cleanup()

    def test_invalid_base_path_spellings_fatal_even_in_dev(self):
        for value in ("upload", "./upload", "/./upload", "/foo/../upload", "/upload%2f"):
            with self.subTest(value=value):
                with tempfile.TemporaryDirectory() as tmp:
                    completed = _run_prod(
                        "from app import config",
                        tmp,
                        CBG_DEV="1",
                        BASE_PATH=value,
                        PUBLIC_BASE_URL="https://classboardgames.com/upload",
                        PORTAL_ORIGIN="https://classboardgames.com",
                        SESSION_COOKIE_SECURE="0",
                    )
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn("BASE_PATH", completed.stderr)

    def test_production_still_rejects_nonempty_base_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run_prod("from app import config", tmp, BASE_PATH="/portal")
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("BASE_PATH", completed.stderr)


class MixedCasePlayFrameCookieTests(_AppCase):
    """CBG-SEC-150: mixed-case PLAY-FRAME plus leftover dot-segment PATH_INFO."""

    def test_classifier_collapses_dots_and_keeps_case_sensitive_kind(self):
        from app.routes.api_play import player_session_blocked, player_surface_kind

        # Kind stays a portal miss so Lane H/C CSP on `/PLAY-FRAME` is unchanged.
        # Session block is broader and covers leftover `/./` PATH_INFO.
        self.assertEqual(player_surface_kind("/./play-frame/x"), "")
        self.assertEqual(player_surface_kind("/foo/../play-frame/x"), "")
        self.assertEqual(player_surface_kind("/./PLAY-FRAME/x"), "")
        self.assertEqual(player_surface_kind("/foo/../PLAY-FRAME/x"), "")
        self.assertEqual(player_surface_kind("/pLaY-fRaMe/x"), "")
        self.assertEqual(player_surface_kind("/play-frame/x"), "frame")
        self.assertTrue(player_session_blocked("/./play-frame/x"))
        self.assertTrue(player_session_blocked("/foo/../play-frame/x"))
        self.assertTrue(player_session_blocked("/./PLAY-FRAME/x"))
        self.assertTrue(player_session_blocked("/foo/../pLaY-fRaMe/x"))
        self.assertTrue(player_session_blocked("/pLaY-fRaMe/x"))
        self.assertFalse(player_session_blocked("/x/play-frame/y"))
        self.assertFalse(player_session_blocked("/play-frame-not"))

    def test_dot_segment_and_mixed_case_paths_do_not_set_cookie(self):
        self._create_user("pathcook")
        browser = self._login("pathcook", client=self.app.test_client())
        for path in (
            "/play-frame/missing-game",
            "/PLAY-FRAME/missing-game",
            "/pLaY-fRaMe/missing-game",
            "/Play-Frame/missing-game",
            "/./play-frame/missing-game",
            "/./PLAY-FRAME/missing-game",
            "/./pLaY-fRaMe/missing-game",
            "/foo/../play-frame/missing-game",
            "/foo/../PLAY-FRAME/missing-game",
            "/foo/../pLaY-fRaMe/missing-game",
            "/game-asset/missing/game.js",
            "/./game-asset/missing/game.js",
            "/foo/../GAME-ASSET/missing/game.js",
        ):
            with self.subTest(path=path):
                response = self._get_pathinfo(browser, path)
                self._assert_no_session_cookie(response, path)
                response.close()

    def test_substring_player_paths_remain_portal(self):
        response = self.client.get("/x/play-frame/y")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"portal.js", response.data)
        response.close()


class LoginSidRaceTests(_AppCase):
    """CBG-SEC-151: login must not delete another user's sid; dangling sid is stale."""

    def test_login_user_does_not_delete_foreign_sid(self):
        from app.db import fetchone, get_db
        from app.services.auth_service import login_user

        self._create_user("alice")
        self._create_user("bob")
        alice = self._login("alice", client=self.app.test_client())
        with alice.session_transaction() as stored:
            victim_sid = stored["sid"]
            victim_uid = stored["uid"]
        with self.app.test_request_context("/login", method="POST"):
            from flask import session

            session["sid"] = victim_sid
            session["uid"] = victim_uid
            result = login_user("bob", "SecurePass!23")
            self.assertTrue(result["ok"])
            self.assertNotEqual(session.get("sid"), victim_sid)
        with get_db() as db:
            row = fetchone(db, "SELECT user_id FROM sessions WHERE id = ?", (victim_sid,))
        self.assertIsNotNone(row)
        self.assertEqual(int(row["user_id"]), victim_uid)

    def test_same_user_relogin_still_deletes_this_cookie_sid(self):
        from app.db import fetchone, get_db
        from app.services.auth_service import login_user

        self._create_user("rotate")
        browser = self._login("rotate", client=self.app.test_client())
        with browser.session_transaction() as stored:
            old_sid = stored["sid"]
            uid = stored["uid"]
        with self.app.test_request_context("/login", method="POST"):
            from flask import session

            session["sid"] = old_sid
            session["uid"] = uid
            result = login_user("rotate", "SecurePass!23")
            self.assertTrue(result["ok"])
            new_sid = session.get("sid")
        self.assertTrue(new_sid)
        self.assertNotEqual(new_sid, old_sid)
        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (old_sid,)))
            self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (new_sid,)))

    def test_sid_without_uid_is_cleared_and_cannot_delete_victim_row(self):
        from app.db import fetchone, get_db

        self._create_user("alice")
        self._create_user("bob")
        browser = self._login("alice", client=self.app.test_client())
        with browser.session_transaction() as stored:
            leftover = stored["sid"]
            stored.pop("uid", None)
        bounced = browser.get("/dashboard")
        self.assertEqual(bounced.status_code, 302)
        self.assertIn("/login", bounced.headers.get("Location", ""))
        bounced.close()
        with browser.session_transaction() as stored:
            self.assertNotIn("sid", stored)
        with get_db() as db:
            self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (leftover,)))
        self._login("bob", client=browser)
        with get_db() as db:
            self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (leftover,)))

    def test_concurrent_same_user_logins_do_not_drop_other_accounts(self):
        from app.db import fetchall, get_db
        from app.services.auth_service import login_user

        self._create_user("alice")
        self._create_user("bob")
        alice = self._login("alice", client=self.app.test_client())
        bob = self._login("bob", client=self.app.test_client())
        with alice.session_transaction() as stored:
            alice_sid = stored["sid"]
            alice_uid = stored["uid"]
        with bob.session_transaction() as stored:
            bob_sid = stored["sid"]

        errors = []

        def _relogin():
            try:
                with self.app.test_request_context("/login", method="POST"):
                    from flask import session

                    session["sid"] = alice_sid
                    session["uid"] = alice_uid
                    login_user("alice", "SecurePass!23")
            except Exception as exc:
                errors.append(repr(exc))

        threads = [threading.Thread(target=_relogin) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertFalse(errors)
        with get_db() as db:
            bob_row = [row for row in fetchall(db, "SELECT id, user_id FROM sessions") if row["id"] == bob_sid]
        self.assertEqual(len(bob_row), 1)
        self.assertEqual(int(bob_row[0]["user_id"]), 2)


class FlaskAndWorkerSetCookie2Tests(_AppCase):
    """CBG-SEC-152: Flask player surfaces strip Set-Cookie2; Worker still drops it."""

    def setUp(self):
        super().setUp()

        @self.app.after_request
        def _inject_cookie2(resp):
            resp.headers.add("Set-Cookie2", 'cbg_portal_session="toss"; Version=1; Path=/')
            resp.headers.add("Set-Cookie2", 'legacy="1"; Version=1')
            return resp

        self._create_user("ck2")
        self.browser = self._login("ck2", client=self.app.test_client())

    def test_injected_set_cookie2_is_stripped_on_player_and_casefold_paths(self):
        for path in (
            "/play-frame/missing-game",
            "/PLAY-FRAME/missing-game",
            "/pLaY-fRaMe/missing-game",
            "/./play-frame/missing-game",
            "/game-asset/missing/x.js",
        ):
            with self.subTest(path=path):
                response = self._get_pathinfo(self.browser, path)
                self.assertFalse(response.headers.getlist("Set-Cookie"), path)
                self.assertFalse(response.headers.getlist("Set-Cookie2"), path)
                self.assertNotIn("Set-Cookie2", response.headers)
                response.close()

    def test_portal_html_may_keep_injected_set_cookie2_off_player_paths(self):
        response = self.browser.get("/dashboard")
        self.assertTrue(response.headers.getlist("Set-Cookie2"))
        response.close()

    def test_worker_strips_set_cookie2_and_set_cookie(self):
        node = shutil.which("node")
        if node is None:
            raise unittest.SkipTest("Node.js is required for Worker execution tests")
        self.assertTrue(DEPLOYABLE_WORKER.is_file())
        encoded = DEPLOYABLE_WORKER.read_bytes().hex()
        harness = r"""
import { Buffer } from "buffer";
const bytes = Buffer.from(process.env.R3E_WORKER_HEX, "hex");
const mod = await import("data:text/javascript;base64," + bytes.toString("base64"));
const worker = mod.default;
const calls = [];
globalThis.fetch = async (url, init = {}) => {
  const headers = new Headers(init.headers || {});
  calls.push({ cookie: headers.get("cookie"), names: [...headers.keys()] });
  const origin = new Headers({ "content-type": "text/html; charset=utf-8" });
  origin.append("Set-Cookie", "__Host-cbg_portal_session=real");
  origin.append("Set-Cookie", "cbg_portal_session=legacy");
  origin.append("Set-Cookie2", "obsolete=1; Version=1");
  origin.append("SET-COOKIE2", 'legacy="2"; Version=1');
  return new Response("<html>game</html>", { status: 200, headers: origin });
};
const env = {
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://classboardgames.com",
};
const request = new Request("https://play.classboardgames.com/play-frame/math-game", {
  headers: { cookie: "__Host-cbg_portal_session=stolen" },
});
const response = await worker.fetch(request, env);
const getSetCookie = typeof response.headers.getSetCookie === "function"
  ? response.headers.getSetCookie()
  : [];
console.log(JSON.stringify({
  status: response.status,
  getSetCookie,
  get: response.headers.get("set-cookie"),
  cookie2: response.headers.get("set-cookie2"),
  forwardedCookie: calls[0] ? calls[0].cookie : "NO_FETCH",
  forwardedNames: calls[0] ? calls[0].names : [],
}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
            env={**os.environ, "R3E_WORKER_HEX": encoded},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["status"], 200)
        self.assertEqual(payload["getSetCookie"], [])
        self.assertIsNone(payload["get"])
        self.assertIsNone(payload["cookie2"])
        self.assertIsNone(payload["forwardedCookie"])
        self.assertNotIn("cookie", payload["forwardedNames"])


class HostPrefixUnchangedTests(_AppCase):
    extra_env = {"SESSION_COOKIE_SECURE": "1"}

    def test_configured_name_is_still_host_prefixed(self):
        self.assertEqual(self.cookie_name, HOST_PROD)


if __name__ == "__main__":
    unittest.main()
