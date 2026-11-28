"""Wave-2 Round-2 Lane E: session/CSRF encoding, cookie case, path, TOCTOU.

IDs: CBG-SEC-088 … CBG-SEC-092. Round-1 028–032 stay in w2e_session.
"""
from __future__ import annotations

import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2e-r2-session-secret-key-32ch!!")

PRODUCTION_PORTAL = "https://portal.classboardgames.com"
TEST_SECRET = "w2e-r2-session-secret-key-32ch!!"
HOST_PROD = "__Host-cbg_portal_session"
LEGACY_COOKIE = "cbg_portal_session"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare" / "player-worker.js"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r2e.sqlite3"),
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


class CsrfEncodingTests(_AppCase):
    """CBG-SEC-088: encoded / non-ASCII CSRF must 400, never 500, never mutate."""

    def setUp(self):
        super().setUp()

        @self.app.route("/r2e-boom", methods=["POST"])
        def r2e_boom():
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

    def test_non_ascii_csrf_is_400_not_500_and_does_not_leak_secret(self):
        secret = self.app.config["SECRET_KEY"]
        for label, value in (
            ("bom", "\ufeff" + self.token),
            ("rtl", "\u202e" + self.token),
            ("accent", self.token + "é"),
            ("emoji", self.token + "😀"),
            ("latin1", self.token + "\u00ff"),
        ):
            with self.subTest(label=label):
                response = self._post_profile(value)
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 400, label)
                self.assertNotIn(secret, body)
                self.assertNotIn("Traceback", body)
                self.assertNotIn("TypeError", body)
                self.assertNotIn("compare_digest", body)
                self.assertNotIn(self.token, body)
                from app.db import fetchone, get_db

                with get_db() as db:
                    row = fetchone(
                        db,
                        "SELECT display_name FROM users WHERE username = ?",
                        ("csrfenc",),
                    )
                self.assertNotEqual(row["display_name"], "Nope", label)
                response.close()

    def test_encoded_csrf_mutations_do_not_authenticate(self):
        cases = {
            "padded": " " + self.token + " ",
            "newline": self.token + "\n",
            "null": self.token + "\x00",
            "double_percent": f"%25{ord(self.token[0]):02X}" + self.token[1:],
            "html_entity": "&#" + self.token,
            "wrong_case_field": None,
        }
        for label, value in cases.items():
            with self.subTest(label=label):
                if label == "wrong_case_field":
                    response = self.browser.post(
                        "/settings/profile",
                        data={"display_name": "Nope", "bio": "x", "CSRF_TOKEN": self.token},
                    )
                else:
                    response = self.browser.open(
                        "/settings/profile",
                        method="POST",
                        data=f"display_name=Nope&bio=x&csrf_token={value}",
                        content_type="application/x-www-form-urlencoded",
                    )
                self.assertEqual(response.status_code, 400, label)
                response.close()

    def test_standard_form_percent_encoding_of_dash_still_binds(self):
        encoded = quote(self.token, safe="")
        response = self.browser.open(
            "/settings/profile",
            method="POST",
            data=f"display_name=Bound&bio=ok&csrf_token={encoded}",
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 302)
        response.close()

    def test_csrf_utf8_encode_is_the_compare_path_not_str_digest(self):
        """400-on-non-ASCII is not enough: TypeError-catch str digest also 400s."""
        from app.services.csrf import _tokens_match

        src = inspect.getsource(_tokens_match)
        self.assertTrue(
            '.encode("utf-8")' in src or '.encode("ascii")' in src,
            src,
        )
        self.assertIn("compare_digest(left, right)", src)
        self.assertNotIn("compare_digest(expected, provided)", src)
        self.assertNotRegex(src, r"except\s+\(?TypeError")
        self.assertTrue(_tokens_match(self.token, self.token))
        self.assertFalse(_tokens_match(self.token, "\ufeff" + self.token))
        self.assertFalse(_tokens_match(self.token, self.token + "é"))

    def test_500_after_valid_csrf_does_not_leak_secret_or_sid(self):
        with self.browser.session_transaction() as session:
            sid = session["sid"]
        response = self.browser.post("/r2e-boom", data={"csrf_token": self.token})
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(self.app.config["SECRET_KEY"], body)
        self.assertNotIn("Traceback", body)
        self.assertNotIn("RuntimeError", body)
        self.assertNotIn("boom-leak-", body)
        self.assertNotIn(sid, body)
        response.close()


class HostCookieCaseTests(_AppCase):
    """CBG-SEC-092: case/encoding of cookie names must not shadow __Host-."""

    extra_env = {"SESSION_COOKIE_SECURE": "1"}

    def test_configured_name_is_host_prefixed(self):
        self.assertEqual(self.cookie_name, HOST_PROD)

    def test_case_variant_and_encoded_names_do_not_authenticate(self):
        self._create_user("hostcase")
        browser = self._login("hostcase", client=self.app.test_client())
        good = browser.get_cookie(HOST_PROD)
        self.assertIsNotNone(good)
        variants = (
            HOST_PROD.lower(),
            HOST_PROD.upper(),
            HOST_PROD.swapcase(),
            "__host-cbg_portal_session",
            "__HOST-cbg_portal_session",
            "%5F%5FHost-cbg_portal_session",
            LEGACY_COOKIE,
        )
        for name in variants:
            with self.subTest(name=name):
                client = self.app.test_client()
                client.set_cookie(name, good.value)
                response = client.get("/dashboard")
                self.assertEqual(response.status_code, 302)
                self.assertIn("/login", response.headers.get("Location", ""))
                response.close()

    def test_mixed_case_shadow_does_not_replace_exact_host_cookie(self):
        self._create_user("hostmix")
        browser = self._login("hostmix", client=self.app.test_client())
        good = browser.get_cookie(HOST_PROD).value
        mixed = self.app.test_client()
        mixed.set_cookie(HOST_PROD.lower(), "attacker-shadow")
        mixed.set_cookie(HOST_PROD, good)
        response = mixed.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        response.close()

        only_lower = self.app.test_client()
        only_lower.set_cookie(HOST_PROD.lower(), good)
        bounced = only_lower.get("/dashboard")
        self.assertEqual(bounced.status_code, 302)
        bounced.close()

    def test_raw_cookie_header_is_case_sensitive_for_host_name(self):
        self._create_user("hostraw")
        browser = self._login("hostraw", client=self.app.test_client())
        good = browser.get_cookie(HOST_PROD).value
        exact = self.app.test_client()
        exact.set_cookie(HOST_PROD, good)
        response = exact.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        response.close()
        lower = self.app.test_client()
        lower.set_cookie(HOST_PROD.lower(), good)
        bounced = lower.get("/dashboard")
        self.assertEqual(bounced.status_code, 302)
        bounced.close()


class PlayerPathCookieTests(_AppCase):
    """CBG-SEC-089 / CBG-SEC-091: player-like paths must not Set-Cookie."""

    def test_classifier_strips_base_path_and_stays_case_sensitive(self):
        from app.routes.api_play import player_session_blocked, player_surface_kind

        self.assertEqual(player_surface_kind("/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/game-asset/x/y"), "asset")
        self.assertEqual(player_surface_kind("/PLAY-FRAME/x"), "")
        self.assertEqual(player_surface_kind("/GAME-ASSET/x/y"), "")
        self.assertTrue(player_session_blocked("/PLAY-FRAME/x"))
        self.assertTrue(player_session_blocked("/GAME-ASSET/x/y"))
        self.assertFalse(player_session_blocked("/x/play-frame/y"))
        self.assertFalse(player_session_blocked("/play-frame-not"))

    def test_case_fold_and_encoded_player_paths_do_not_set_portal_cookie(self):
        self._create_user("pathcook")
        browser = self._login("pathcook", client=self.app.test_client())
        for path in (
            "/play-frame/missing-game",
            "/PLAY-FRAME/missing-game",
            "/Play-Frame/missing-game",
            "/game-asset/missing/game.js",
            "/GAME-ASSET/missing/game.js",
            "/%70lay-frame/missing-game",
            "/play-frame%2fmissing-game",
        ):
            with self.subTest(path=path):
                response = browser.get(path)
                self.assertFalse(self._set_cookies(response), path)
                self.assertNotIn("Set-Cookie", response.headers)
                response.close()

    def test_substring_player_paths_remain_portal_and_may_set_cookie(self):
        response = self.client.get("/x/play-frame/y")
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"portal.js", response.data)
        response.close()


class PrefixedPlayerCookieTests(unittest.TestCase):
    """CBG-SEC-089: BASE_PATH=/upload player routes must not emit the session."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name, BASE_PATH="/upload")
        from app import create_app
        from app.routes.api_play import player_session_blocked, player_surface_kind

        self.assertEqual(player_surface_kind("/upload/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/upload/game-asset/x/y"), "asset")
        self.assertTrue(player_session_blocked("/upload/play-frame/x"))
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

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

    def test_prefixed_play_frame_does_not_set_cookie(self):
        self._create_user("prefixcook")
        home = self.client.get("/upload/")
        home.close()
        with self.client.session_transaction() as session:
            token = session["_csrf"]
        login = self.client.post(
            "/upload/login",
            data={"login": "prefixcook", "password": "SecurePass!23", "csrf_token": token},
        )
        self.assertEqual(login.status_code, 302)
        login.close()
        dash = self.client.get("/upload/dashboard")
        self.assertEqual(dash.status_code, 200)
        dash.close()
        frame = self.client.get("/upload/play-frame/missing-game")
        self.assertNotIn("Set-Cookie", frame.headers)
        self.assertFalse(frame.headers.getlist("Set-Cookie"))
        self.assertIn(b"Player resource unavailable.", frame.data)
        frame.close()
        posted = self.client.post("/upload/play-frame/missing-game", data={"title": "x"})
        self.assertNotIn("Set-Cookie", posted.headers)
        posted.close()

    def test_production_nondev_rejects_nonempty_base_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run_prod(
                "from app import config",
                tmp,
                BASE_PATH="/upload",
            )
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("BASE_PATH", completed.stderr)


class SessionToctouTests(_AppCase):
    """CBG-SEC-090: revoked sid cannot mutate even if g.user was already loaded."""

    def test_in_request_sid_delete_blocks_profile_mutation(self):
        from flask import request, session
        from app.db import execute, fetchone, get_db

        @self.app.before_request
        def revoke_after_load():
            if request.headers.get("X-R2E-Revoke") != "1":
                return
            sid = session.get("sid")
            if not sid:
                return
            with get_db() as db:
                execute(db, "DELETE FROM sessions WHERE id = ?", (sid,))

        self._create_user("toctou")
        browser = self._login("toctou", client=self.app.test_client())
        token = self._csrf(browser)
        with browser.session_transaction() as stored:
            sid = stored["sid"]
        mutated = browser.post(
            "/settings/profile",
            data={"display_name": "Hax", "bio": "toctou", "csrf_token": token},
            headers={"X-R2E-Revoke": "1"},
        )
        self.assertEqual(mutated.status_code, 302)
        self.assertIn("/login", mutated.headers.get("Location", ""))
        mutated.close()
        with get_db() as db:
            user = fetchone(db, "SELECT display_name FROM users WHERE username = ?", ("toctou",))
            row = fetchone(db, "SELECT id FROM sessions WHERE id = ?", (sid,))
        self.assertEqual(user["display_name"], "toctou")
        self.assertIsNone(row)

    def test_login_deletes_previous_sid_from_this_cookie(self):
        from app.db import fetchone, get_db
        from app.services.auth_service import login_user

        self._create_user("rotate")
        browser = self._login("rotate", client=self.app.test_client())
        with browser.session_transaction() as stored:
            old_sid = stored["sid"]
        with self.app.test_request_context("/login", method="POST"):
            from flask import session

            session["sid"] = old_sid
            session["uid"] = 1
            result = login_user("rotate", "SecurePass!23")
            self.assertTrue(result["ok"])
            new_sid = session.get("sid")
        self.assertTrue(new_sid)
        self.assertNotEqual(new_sid, old_sid)
        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (old_sid,)))
            self.assertIsNotNone(fetchone(db, "SELECT id FROM sessions WHERE id = ?", (new_sid,)))


class WorkerSetCookieStripTests(unittest.TestCase):
    """CBG-SEC-092: Worker strip is asserted via getSetCookie, not entries()."""

    def test_worker_strips_all_set_cookie_and_does_not_forward_cookie(self):
        node = shutil.which("node")
        if node is None:
            raise unittest.SkipTest("Node.js is required for Worker execution tests")
        self.assertTrue(DEPLOYABLE_WORKER.is_file())
        encoded = DEPLOYABLE_WORKER.read_bytes().hex()
        harness = r"""
import { Buffer } from "buffer";
const bytes = Buffer.from(process.env.R2E_WORKER_HEX, "hex");
const mod = await import("data:text/javascript;base64," + bytes.toString("base64"));
const worker = mod.default;
const calls = [];
globalThis.fetch = async (url, init = {}) => {
  const headers = new Headers(init.headers || {});
  calls.push({ cookie: headers.get("cookie"), names: [...headers.keys()] });
  const origin = new Headers({ "content-type": "text/html; charset=utf-8" });
  origin.append("Set-Cookie", "__Host-cbg_portal_session=real");
  origin.append("Set-Cookie", "cbg_portal_session=legacy");
  origin.append("SET-COOKIE", "tossed=1");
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
  entriesHas: Object.prototype.hasOwnProperty.call(
    Object.fromEntries(response.headers.entries()), "set-cookie"
  ),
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
            env={**os.environ, "R2E_WORKER_HEX": encoded},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["status"], 200)
        self.assertEqual(payload["getSetCookie"], [])
        self.assertIsNone(payload["get"])
        self.assertFalse(payload["entriesHas"])
        self.assertIsNone(payload["forwardedCookie"])
        self.assertNotIn("cookie", payload["forwardedNames"])


if __name__ == "__main__":
    unittest.main()
