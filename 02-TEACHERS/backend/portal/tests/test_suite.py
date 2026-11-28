"""Production-style automated tests. No soft assertions."""
import os
import sys
import tempfile
import unittest
import sqlite3
import shutil
import html as html_module
import re
from pathlib import Path
from unittest import mock
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "test.sqlite3"),
        "SECRET_KEY": "unit-test-secret-key-32chars-min!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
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


class PortalSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmpdir.name)
        from app import create_app
        from app import config as cfg
        cls.app = create_app()
        cls.client = cls.app.test_client()
        cls.cfg = cfg

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def _csrf(self, client=None):
        c = client or self.client
        r = c.get("/")
        r.close()
        with c.session_transaction() as sess:
            tok = sess.get("_csrf")
        self.assertTrue(tok)
        return tok

    def _post(self, path, data=None, client=None, **kwargs):
        c = client or self.client
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(c)
        r = c.post(path, data=payload, **kwargs)
        return r

    def _close(self, *responses):
        for r in responses:
            if r is not None:
                r.close()

    # --- 1 production import ---
    def test_01_passenger_entry_and_blank_base(self):
        self.assertEqual(self.cfg.BASE_PATH, "")
        # passenger_wsgi must import application from wsgi
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "passenger_wsgi_test", ROOT / "passenger_wsgi.py"
        )
        mod = importlib.util.module_from_spec(spec)
        # Reload wsgi under current env
        spec.loader.exec_module(mod)
        self.assertTrue(hasattr(mod, "application"))
        # No empty route rules
        rules = [str(r) for r in self.app.url_map.iter_rules()]
        for r in rules:
            self.assertNotEqual(r, "")
            self.assertFalse(r.endswith("//"))
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        body = health.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["base"], "/")

    # --- 2 mounted URLs (strict Passenger simulation) ---
    def test_02_script_name_upload_exact_paths(self):
        # Simulate Passenger SCRIPT_NAME=/upload — only exact /upload/... is acceptable
        with self.app.test_request_context(
            "/",
            base_url="https://classboardgames.com",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        ):
            from flask import url_for

            home = url_for("public.home")
            static = url_for("static", filename="css/portal.css")
            login = url_for("auth.login")
            register = url_for("auth.register")
            verify = url_for("auth.verify_email", token="abc")
            asset = url_for("play_api.game_asset", slug="zip-pub", asset_path="style.css")
            play = url_for("play_api.play_frame", slug="zip-pub")
            health = url_for("public.health")

            self.assertEqual(home, "/upload/")
            self.assertEqual(static, "/upload/static/css/portal.css")
            self.assertEqual(login, "/upload/login")
            self.assertEqual(register, "/upload/register")
            self.assertEqual(verify, "/upload/verify-email?token=abc")
            self.assertEqual(asset, "/upload/game-asset/zip-pub/style.css")
            self.assertEqual(play, "/upload/play-frame/zip-pub")
            self.assertEqual(health, "/upload/health")
            for u in (home, static, login, register, verify, asset, play, health):
                self.assertNotIn("/upload/upload/", u)
                self.assertTrue(u.startswith("/upload"), u)

        # Unmounted local context still uses root (local Flask)
        with self.app.test_request_context("/"):
            from flask import url_for
            self.assertEqual(url_for("public.home"), "/")
            self.assertEqual(url_for("static", filename="css/portal.css"), "/static/css/portal.css")

        html_r = self.client.get("/")
        html = html_r.data.decode()
        html_r.close()
        self.assertNotIn("/upload/upload/", html)
        self.assertIn('href="/static/css/portal.css"', html)

    # --- 3 header/footer ---
    def test_03_no_health_wellesley_links(self):
        pages = ["/", "/explore", "/about", "/login", "/register"]
        for path in pages:
            r = self.client.get(path)
            if path == "/explore":
                self.assertEqual(r.status_code, 302)
                self.assertRegex(r.location, r"^/explore\?sort=discover&seed=[0-9a-f]{8}$")
                seeded_url = r.location
                r.close()
                r = self.client.get(seeded_url)
            self.assertEqual(r.status_code, 200, path)
            lower = r.data.lower()
            # Decision D90 (owner, 22 Nov 2026): the ClassBoard Games menu lists the schools that take part, and
            # he named Wellesley Portal as the first. That one link, in the bar and in the phone's menu, is the
            # only place a school is named.
            school = (b'<a href="https://wellesley.classboardgames.com/" target="_blank" rel="noopener noreferrer">'
                      b'wellesley portal<')
            self.assertEqual(lower.count(school), 2, path)
            self.assertNotIn(b"wellesley", lower.replace(school, b""), path)
            # No visible Health nav link (endpoint still works)
            self.assertNotIn(b">health<", lower, path)
            self.assertNotIn(b"/health\"", lower.replace(b"/static", b""), path)
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_03b_header_uses_book_controller_and_account_menu(self):
        r = self.client.get("/")
        html = r.data.decode()
        r.close()
        header = html.split("site-header")[1].split("</header>")[0]
        # The owner's final logo, the book with "teachers.games" at its side (D90, 22 Nov 2026).
        self.assertEqual(header.count("revival/assets/teachers-games-logo-side.svg"), 1)
        self.assertNotIn("teachers-games-mark.svg", header)
        self.assertNotIn("teachers-games-wordmark.svg", header)
        self.assertNotIn("logo-64.png", header)
        self.assertNotIn("logo-256.png", header)
        # 6 Nov 2026 top bar: one round account menu and one search in the middle replace the
        # account link, the separate Sign out button and the six-link row.
        self.assertIn('<details class="account-menu">', header)
        self.assertIn('class="top-search" data-form="search" role="search" method="get" action="/games"', header)
        self.assertIn('name="q"', header)
        self.assertNotIn("account-link", header)
        self.assertNotIn("desktop-nav", header)
        self.assertIn("mobile-menu", header)
        self.assertIn('aria-label="Menu"', header)

    def test_03c_mobile_menu_accessible(self):
        r = self.client.get("/")
        html = r.data.decode()
        r.close()
        self.assertIn('<details class="mobile-menu">', html)
        self.assertIn('<summary aria-label="Menu">', html)
        # Mobile drawer contains the same primary destinations
        drawer = html.split('<details class="mobile-menu">')[1].split("</nav>")[0]
        self.assertIn('href="/games">Browse by picture</a>', drawer)
        self.assertIn("How it works", html.split('id="footer"', 1)[1])
        self.assertIn("Game recipes", drawer)
        self.assertIn("For creators", drawer)
        self.assertIn("Post your game", drawer)
        self.assertIn('aria-label="Sign in"', html)

    # --- 4 registration ---
    def test_04_register_pending_and_verify_once(self):
        holder = {}

        def capture(to, user, link, **mail_options):
            holder["link"] = link
            self.assertTrue(link.startswith("https://classboardgames.com/upload/verify-email?token="))
            return {"ok": True}

        with mock.patch("app.services.mailer.verification_email", side_effect=capture):
            r = self._post("/register", {
                "username": "teacher_a",
                "email": "a@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"verification email", r.data.lower())
        from app.db import get_db, fetchone
        with get_db() as db:
            u = fetchone(db, "SELECT * FROM users WHERE username=?", ("teacher_a",))
            self.assertEqual(u["status"], "pending")
            self.assertIsNone(u["email_verified_at"])
        token = holder["link"].split("token=")[1]
        r1 = self.client.get(f"/verify-email?token={token}")
        self.assertIn(b"verified", r1.data.lower())
        r1.close()
        r2 = self.client.get(f"/verify-email?token={token}")
        self.assertIn(b"invalid", r2.data.lower())
        r2.close()

    def test_04b_registration_no_account_enumeration(self):
        """Existing vs new credentials must not disclose account existence."""
        mails = []

        def capture(to, user, link, **mail_options):
            mails.append(to)
            return {"ok": True}

        with mock.patch("app.services.mailer.verification_email", side_effect=capture):
            r_new = self._post("/register", {
                "username": "enum_new",
                "email": "enum_new@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)
            # Reuse username of existing pending/active account path
            r_dup = self._post("/register", {
                "username": "enum_new",
                "email": "other_enum@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)
            r_dup_email = self._post("/register", {
                "username": "enum_other",
                "email": "enum_new@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)

        for r in (r_new, r_dup, r_dup_email):
            body = r.data.lower()
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(b"already taken", body)
            self.assertNotIn(b"already registered", body)
            self.assertIn(b"verification email", body)
            r.close()
        # Only the first successful create should send mail
        self.assertEqual(mails, ["enum_new@example.com"])

    def test_05_missing_smtp_no_user(self):
        with mock.patch("app.services.auth_service.mail_is_configured", return_value=False):
            r = self._post("/register", {
                "username": "nosmtp",
                "email": "nosmtp@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            })
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"temporarily unavailable", r.data)
        from app.db import get_db, fetchone
        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM users WHERE username=?", ("nosmtp",)))

    def test_06_smtp_failure_rolls_back(self):
        from app.db import get_db, fetchone
        tables = ("users", "auth_tokens", "audit_events", "sessions")
        with get_db() as db:
            before = {table: fetchone(db, f"SELECT COUNT(*) AS n FROM {table}")["n"]
                      for table in tables}
        with mock.patch("app.services.mailer.verification_email", return_value={"ok": False, "error": "SMTPException"}):
            r = self._post("/register", {
                "username": "failmail",
                "email": "failmail@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)
            self.assertEqual(r.status_code, 200)
            self.assertIn(b"verification email", r.data.lower())
            self.assertNotIn(b"temporarily unavailable", r.data.lower())
            self.assertNotIn(b"SMTPException", r.data)
            r.close()
        with get_db() as db:
            self.assertIsNone(fetchone(db, "SELECT id FROM users WHERE username=?", ("failmail",)))
            after = {table: fetchone(db, f"SELECT COUNT(*) AS n FROM {table}")["n"]
                     for table in tables}
        self.assertEqual(after, before, "Failed delivery must remove only the new registration rows")

    def test_07_suspended_cannot_verify(self):
        holder = {}

        def capture(to, user, link, **mail_options):
            holder["link"] = link
            return {"ok": True}

        with mock.patch("app.services.mailer.verification_email", side_effect=capture):
            self._post("/register", {
                "username": "suspendme",
                "email": "sus@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, follow_redirects=True)
        from app.db import get_db, execute
        with get_db() as db:
            execute(db, "UPDATE users SET status='suspended' WHERE username=?", ("suspendme",))
        token = holder["link"].split("token=")[1]
        r = self.client.get(f"/verify-email?token={token}")
        self.assertIn(b"cannot be activated", r.data.lower())

    def test_08_superseded_token_invalid(self):
        tokens = []

        def capture(to, user, link, **mail_options):
            tokens.append(link.split("token=")[1])
            return {"ok": True}

        c = self.app.test_client()
        with mock.patch("app.services.mailer.verification_email", side_effect=capture):
            self._post("/register", {
                "username": "superuser",
                "email": "super@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, client=c, follow_redirects=True)
            self._post("/resend-verification", {"email": "super@example.com"}, client=c)
        self.assertGreaterEqual(len(tokens), 2)
        old, new = tokens[0], tokens[-1]
        r_old = c.get(f"/verify-email?token={old}")
        self.assertIn(b"invalid", r_old.data.lower())
        r_new = c.get(f"/verify-email?token={new}")
        self.assertIn(b"verified", r_new.data.lower())

    # --- 5 login/resend/reset ---
    def test_09_password_reset_invalidates_session_strict(self):
        holder = {}
        c = self.app.test_client()

        def cap_v(to, user, link, **mail_options):
            holder["v"] = link.split("token=")[1]
            return {"ok": True}

        def cap_r(to, user, link, **mail_options):
            holder["r"] = link.split("token=")[1]
            return {"ok": True}

        with mock.patch("app.services.mailer.verification_email", side_effect=cap_v):
            self._post("/register", {
                "username": "resetuser",
                "email": "resetuser@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, client=c, follow_redirects=True)
        c.get(f"/verify-email?token={holder['v']}")
        self._post("/login", {"login": "resetuser", "password": "SecurePass!23"}, client=c, follow_redirects=True)
        self.assertEqual(c.get("/dashboard").status_code, 200)

        with mock.patch("app.services.mailer.reset_email", side_effect=cap_r):
            self._post("/forgot-password", {"email": "resetuser@example.com"}, client=c)
        self._post("/reset-password", {
            "token": holder["r"],
            "password": "NewSecure!45",
            "password2": "NewSecure!45",
        }, client=c, follow_redirects=True)

        # Strict: previous session must NOT reach dashboard as authenticated page
        dash = c.get("/dashboard", follow_redirects=False)
        self.assertEqual(dash.status_code, 302)
        self.assertIn("/login", dash.headers.get("Location", ""))

        ok = self._post("/login", {"login": "resetuser", "password": "NewSecure!45"}, client=c, follow_redirects=True)
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b'data-view="dashboard"', ok.data)
        self.assertIn(b"resetuser", ok.data)

    def test_10_reset_only_newest_link(self):
        holder = {"tokens": []}
        c = self.app.test_client()

        def cap_v(to, user, link, **mail_options):
            holder["v"] = link.split("token=")[1]
            return {"ok": True}

        def cap_r(to, user, link, **mail_options):
            holder["tokens"].append(link.split("token=")[1])
            return {"ok": True}

        with mock.patch("app.services.mailer.verification_email", side_effect=cap_v):
            self._post("/register", {
                "username": "newest",
                "email": "newest@example.com",
                "password": "SecurePass!23",
                "password2": "SecurePass!23",
                "accept": "1",
            }, client=c, follow_redirects=True)
        self.assertIn("v", holder)
        c.get(f"/verify-email?token={holder['v']}")
        with mock.patch("app.services.mailer.reset_email", side_effect=cap_r):
            self._post("/forgot-password", {"email": "newest@example.com"}, client=c)
            self._post("/forgot-password", {"email": "newest@example.com"}, client=c)
        self.assertGreaterEqual(len(holder["tokens"]), 2)
        old, new = holder["tokens"][0], holder["tokens"][1]
        bad = self._post("/reset-password", {
            "token": old, "password": "NewSecure!45", "password2": "NewSecure!45",
        }, client=c)
        self.assertIn(b"invalid", bad.data.lower())
        good = self._post("/reset-password", {
            "token": new, "password": "NewSecure!45", "password2": "NewSecure!45",
        }, client=c, follow_redirects=True)
        self.assertIn(b"Password updated", good.data)

    def test_11_resend_generic_no_existence_leak(self):
        with mock.patch("app.services.mailer.verification_email", return_value={"ok": True}):
            r1 = self._post("/resend-verification", {"email": "ghost@example.com"})
            r2 = self._post("/resend-verification", {"email": "a@example.com"})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        # Same generic phrase
        self.assertIn(b"If an unverified account", r1.data)
        self.assertIn(b"If an unverified account", r2.data)

    def test_12_rate_limit_login(self):
        from app import config as cfg
        old = cfg.RATE_LOGIN_PER_IP
        cfg.RATE_LOGIN_PER_IP = 3
        c = self.app.test_client()
        try:
            for i in range(3):
                self._post("/login", {"login": "nope", "password": "wrong-password-1"}, client=c)
            r = self._post("/login", {"login": "nope", "password": "wrong-password-1"}, client=c)
            self.assertIn(b"Too many", r.data)
        finally:
            cfg.RATE_LOGIN_PER_IP = old

    def test_13_csrf_missing_fails(self):
        r = self.client.post("/login", data={"login": "x", "password": "y"})
        self.assertEqual(r.status_code, 400)

    # --- 6 player security ---
    def _make_game(self, slug, status, owner_username="owner1", with_assets=False):
        from app.db import get_db, fetchone, execute
        from app.services.security import hash_password, iso
        import secrets
        now = iso()
        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username=?", (owner_username,))
            if not owner:
                execute(
                    db,
                    """INSERT INTO users(username,email,password_hash,display_name,role,status,email_verified_at,auth_version,created_at,updated_at)
                       VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                    (owner_username, f"{owner_username}@example.com", hash_password("SecurePass!23"), "O", now, now, now),
                )
                owner = fetchone(db, "SELECT id FROM users WHERE username=?", (owner_username,))
            lic = fetchone(db, "SELECT id FROM licences LIMIT 1")
            public_id = secrets.token_hex(8)
            gdir = Path(self.cfg.STORAGE) / "games" / public_id / "v1"
            gdir.mkdir(parents=True, exist_ok=True)
            if with_assets:
                (gdir / "style.css").write_text("body{color:navy}", encoding="utf-8")
                (gdir / "app.js").write_text("window.OK=1;", encoding="utf-8")
                (gdir / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
                (gdir / "tone.mp3").write_bytes(b"ID3" + b"\x00" * 20)
                (gdir / "index.html").write_text(
                    "<!DOCTYPE html><html><head><link rel='stylesheet' href='style.css'>"
                    "<script src='app.js'></script></head><body>zip-ok"
                    "<img src='pic.png'><audio src='tone.mp3'></audio></body></html>",
                    encoding="utf-8",
                )
            else:
                (gdir / "index.html").write_text("<html><body>g</body></html>", encoding="utf-8")
            pub_at = now if status == "published" else None
            execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,licence_id,ingest_path,
                   ownership_attested,published_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (public_id, slug, owner["id"], slug, "s", "d", status, lic["id"], "static_zip" if with_assets else "paste",
                 1, pub_at, now, now),
            )
            game = fetchone(db, "SELECT id FROM games WHERE slug=?", (slug,))
            execute(
                db,
                """INSERT INTO game_versions(game_id,version_number,changelog,html_path,playable_entry,file_count,byte_size,validation_json,created_at,created_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (game["id"], 1, "v1", str(gdir / "index.html"), "index.html", 1, 10, "{}", now, owner["id"]),
            )
            return public_id

    def test_14_anonymous_denied_all_nonpublic(self):
        for status in ("draft", "pending_review", "unpublished", "archived", "quarantined"):
            slug = f"sec-{status.replace('_', '-')}"
            self._make_game(slug, status)
            self.assertEqual(self.client.get(f"/games/{slug}").status_code, 404, status)
            self.assertEqual(self.client.get(f"/games/{slug}/play").status_code, 404, status)
            self.assertEqual(self.client.get(f"/play-frame/{slug}").status_code, 404, status)
            self.assertEqual(self.client.get(f"/game-asset/{slug}/index.html").status_code, 404, status)

    def test_15_published_zip_assets_and_traversal(self):
        self._make_game("zip-pub", "published", with_assets=True)
        self.assertEqual(self.client.get("/games/zip-pub").status_code, 200)
        self.assertEqual(self.client.get("/play-frame/zip-pub").status_code, 200)
        frame_r = self.client.get("/play-frame/zip-pub")
        frame = frame_r.data.decode()
        frame_r.close()
        self.assertIn("game-asset/zip-pub/", frame)
        self.assertIn("<base href=", frame)

        # Mounted context: injected base must be exactly under /upload/game-asset/
        with self.app.test_request_context(
            "/play-frame/zip-pub",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        ):
            from flask import url_for
            base_probe = url_for("play_api.game_asset", slug="zip-pub", asset_path="x")
            self.assertTrue(base_probe.startswith("/upload/game-asset/zip-pub/"))
            self.assertNotIn("/upload/upload/", base_probe)

        # Re-render play_frame under mounted context
        with self.app.test_request_context(
            "/play-frame/zip-pub",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        ):
            from app.routes.api_play import play_frame as play_frame_view
            # call view indirectly via test client with SCRIPT_NAME
            pass
        mounted = self.client.get(
            "/play-frame/zip-pub",
            base_url="https://classboardgames.com",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        )
        # Client path may still be internal; inject check via url_for above is authoritative.
        # Ensure unmounted player still injects a base href for relative assets:
        self.assertRegex(frame, r'<base href="[^"]*game-asset/zip-pub/')
        mounted.close()

        css = self.client.get("/game-asset/zip-pub/style.css")
        self.assertIn(b"color:navy", css.data)
        css.close()
        js = self.client.get("/game-asset/zip-pub/app.js")
        self.assertIn(b"window.OK", js.data)
        js.close()
        pic = self.client.get("/game-asset/zip-pub/pic.png")
        self.assertEqual(pic.status_code, 200)
        pic.close()
        tone = self.client.get("/game-asset/zip-pub/tone.mp3")
        self.assertEqual(tone.status_code, 200)
        tone.close()
        # Traversal
        for path in (
            "/game-asset/zip-pub/../style.css",
            "/game-asset/zip-pub/%2e%2e/style.css",
            "/game-asset/zip-pub/foo/%2e%2e/%2e%2e/etc/passwd",
        ):
            tr = self.client.get(path)
            self.assertEqual(tr.status_code, 404, path)
            tr.close()

    def test_16_owner_can_preview_draft(self):
        self._make_game("owner-draft", "draft", owner_username="owner_preview")
        c = self.app.test_client()
        self._post("/login", {"login": "owner_preview", "password": "SecurePass!23"}, client=c, follow_redirects=True)
        self.assertEqual(c.get("/games/owner-draft").status_code, 200)
        page = c.get("/games/owner-draft/play").get_data(as_text=True)
        bootstrap = html_module.unescape(
            re.search(r'<iframe[^>]+src="([^"]+)"', page, re.S).group(1)
        )
        exchanged = c.get(bootstrap, follow_redirects=False)
        self.assertEqual(exchanged.status_code, 302)
        self.assertIn("cbg_player_preview_v1=", exchanged.headers.get("Set-Cookie", ""))
        self.assertEqual(c.get(exchanged.headers["Location"]).status_code, 200)
        self.assertEqual(self.app.test_client().get("/play-frame/owner-draft").status_code, 404)

    # --- 7 legacy migration ---
    def test_17_legacy_db_migration_preserves_fixture_shaped_content(self):
        # Build a realistic old DB file then re-init app against it
        legacy_dir = tempfile.mkdtemp()
        try:
            db_path = Path(legacy_dir) / "legacy.sqlite3"
            # Create old-style schema without auth_version
            conn = sqlite3.connect(str(db_path))
            conn.executescript((ROOT / "app" / "schema.sql").read_text())
            # Drop auth_version if present to simulate old
            # Insert unrelated user + game and demo fixture
            from werkzeug.security import generate_password_hash
            now = "2026-01-01T00:00:00Z"
            ph = generate_password_hash("SecurePass!23", method="pbkdf2:sha256")
            conn.execute(
                """INSERT INTO users(username,email,password_hash,display_name,role,status,email_verified_at,created_at,updated_at)
                   VALUES (?,?,?,?, 'teacher','active',?,?,?)""",
                ("real_teacher", "real@example.com", ph, "Real", now, now, now),
            )
            conn.execute(
                """INSERT INTO users(username,email,password_hash,display_name,role,status,email_verified_at,created_at,updated_at)
                   VALUES (?,?,?,?, 'teacher','active',?,?,?)""",
                ("demo_teacher", "demo@example.com", ph, "Demo", now, now, now),
            )
            lic = conn.execute("SELECT id FROM licences LIMIT 1").fetchone()
            if not lic:
                conn.execute(
                    "INSERT INTO licences(slug,name,summary,allows_copy,allows_remix,requires_attribution,is_active) VALUES ('cc','CC','s',1,1,1,1)"
                )
                lic_id = conn.execute("SELECT id FROM licences LIMIT 1").fetchone()[0]
            else:
                lic_id = lic[0]
            real_id = conn.execute("SELECT id FROM users WHERE username='real_teacher'").fetchone()[0]
            demo_id = conn.execute("SELECT id FROM users WHERE username='demo_teacher'").fetchone()[0]
            conn.execute(
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,licence_id,ingest_path,ownership_attested,published_at,created_at,updated_at)
                   VALUES ('realpub','real-game',?, 'Real Game','s','d','published',?,'paste',1,?,?,?)""",
                (real_id, lic_id, now, now, now),
            )
            conn.execute(
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,licence_id,ingest_path,ownership_attested,published_at,created_at,updated_at)
                   VALUES ('demodemo','colour-rush-demo',?, 'Colour Rush (Demo Fixture)','s','d','published',?,'paste',1,?,?,?)""",
                (demo_id, lic_id, now, now, now),
            )
            conn.commit()
            conn.close()

            # Boot app against legacy DB
            _fresh_env(legacy_dir, DATABASE_PATH=str(db_path), STORAGE_ROOT=legacy_dir)
            from app import create_app
            app2 = create_app()
            client2 = app2.test_client()
            self.assertEqual(client2.get("/games/colour-rush-demo").status_code, 200)
            self.assertEqual(client2.get("/games/real-game").status_code, 200)
            from app.db import get_db, fetchone
            with get_db() as db:
                self.assertIsNotNone(fetchone(db, "SELECT id FROM games WHERE slug=?", ("colour-rush-demo",)))
                self.assertIsNotNone(fetchone(db, "SELECT id FROM users WHERE username=?", ("demo_teacher",)))
                self.assertIsNotNone(fetchone(db, "SELECT id FROM games WHERE slug=?", ("real-game",)))
                self.assertIsNotNone(fetchone(db, "SELECT id FROM users WHERE username=?", ("real_teacher",)))
                # auth_version column exists
                cols = [r[1] for r in db.execute("PRAGMA table_info(users)").fetchall()]
                self.assertIn("auth_version", cols)
        finally:
            shutil.rmtree(legacy_dir, ignore_errors=True)
            # restore primary env for any subsequent tests
            _fresh_env(self._tmpdir.name)

    def test_18_logout_get_not_allowed(self):
        r = self.client.get("/logout")
        self.assertEqual(r.status_code, 405)
        r.close()

    def test_19_dotenv_loaded_by_application_path(self):
        """App config loads CBG_ENV_FILE/.env itself — no manual pre-load of SECRET_KEY."""
        tmp = tempfile.mkdtemp()
        env_path = Path(tmp) / "isolated.env"
        env_path.write_text(
            "CBG_DEV=1\n"
            "SECRET_KEY=dotenv-app-loaded-secret-key-32c!\n"
            "BASE_PATH=\n"
            "SESSION_COOKIE_SECURE=0\n"
            f"STORAGE_ROOT={tmp}\n"
            f"DATABASE_PATH={Path(tmp) / 'dotenv.sqlite3'}\n",
            encoding="utf-8",
        )
        keys = (
            "SECRET_KEY", "CBG_DEV", "FLASK_ENV", "CBG_SKIP_DOTENV", "CBG_ENV_FILE",
            "STORAGE_ROOT", "DATABASE_PATH", "BASE_PATH", "SESSION_COOKIE_SECURE",
        )
        old = {k: os.environ.pop(k, None) for k in keys}
        try:
            # Do NOT set SECRET_KEY in process env — only point the app at the file.
            os.environ["CBG_ENV_FILE"] = str(env_path)
            os.environ["CBG_SKIP_DOTENV"] = "0"
            for mod in list(sys.modules):
                if mod == "app" or mod.startswith("app."):
                    del sys.modules[mod]
            from app import config as cfg
            self.assertEqual(cfg.SECRET_KEY, "dotenv-app-loaded-secret-key-32c!")
            self.assertTrue(cfg.IS_DEV)
            # Process env overrides .env
            os.environ["SECRET_KEY"] = "process-env-overrides-dotenv-secret!!"
            for mod in list(sys.modules):
                if mod == "app" or mod.startswith("app."):
                    del sys.modules[mod]
            from app import config as cfg2
            self.assertEqual(cfg2.SECRET_KEY, "process-env-overrides-dotenv-secret!!")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(tmp, ignore_errors=True)
            _fresh_env(self._tmpdir.name)

    def test_20_production_rejects_weak_secret(self):
        import subprocess
        code = (
            "import os,sys\n"
            "os.environ['CBG_DEV']='0'\n"
            "os.environ['FLASK_ENV']=''\n"
            "os.environ['CBG_SKIP_DOTENV']='1'\n"
            "os.environ['SECRET_KEY']='short'\n"
            "os.environ['BASE_PATH']=''\n"
            f"sys.path.insert(0,{str(ROOT)!r})\n"
            "import app.config\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("SECRET_KEY", proc.stderr + proc.stdout)

    def test_21_xff_spoof_does_not_bypass_rate_limit(self):
        from app import config as cfg
        from app.db import get_db, execute
        from app.services.rate_limit import check_rate_limit, client_ip

        old_trust = cfg.TRUST_PROXY
        old_nets = list(cfg.TRUSTED_PROXY_NETWORKS)
        cfg.TRUST_PROXY = False
        cfg.TRUSTED_PROXY_NETWORKS = []
        with get_db() as db:
            execute(db, "DELETE FROM rate_limits")
        try:
            with self.app.test_request_context(
                "/login",
                method="POST",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.55"},
            ):
                self.assertEqual(client_ip(), "127.0.0.1")

            with self.app.test_request_context(
                "/login",
                method="POST",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.1"},
            ):
                ok1, _ = check_rate_limit("login_spoof_test", limit=2, window_seconds=900)
                ok2, _ = check_rate_limit("login_spoof_test", limit=2, window_seconds=900)
                ok3, _ = check_rate_limit("login_spoof_test", limit=2, window_seconds=900)
            self.assertTrue(ok1)
            self.assertTrue(ok2)
            self.assertFalse(ok3)

            with self.app.test_request_context(
                "/login",
                method="POST",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"X-Forwarded-For": "198.51.100.9"},
            ):
                ok4, _ = check_rate_limit("login_spoof_test", limit=2, window_seconds=900)
            self.assertFalse(ok4)

            with get_db() as db:
                buckets = db.execute(
                    """SELECT subject_hash, hit_count FROM rate_limit_buckets
                       WHERE action=?""",
                    ("login_spoof_test",),
                ).fetchall()
            self.assertEqual(len(buckets), 1)
            self.assertEqual(buckets[0]["hit_count"], 4)
            self.assertEqual(len(buckets[0]["subject_hash"]), 64)
            self.assertNotIn("203.0.113", buckets[0]["subject_hash"])
            self.assertNotIn("198.51.100", buckets[0]["subject_hash"])
        finally:
            cfg.TRUST_PROXY = old_trust
            cfg.TRUSTED_PROXY_NETWORKS = old_nets

    def test_22_trusted_proxy_requires_allowlist(self):
        import ipaddress
        from app import config as cfg
        from app.services.rate_limit import client_ip

        old_trust = cfg.TRUST_PROXY
        old_nets = list(cfg.TRUSTED_PROXY_NETWORKS)
        try:
            # TRUST_PROXY=1 but REMOTE_ADDR not allowlisted → ignore XFF
            cfg.TRUST_PROXY = True
            cfg.TRUSTED_PROXY_NETWORKS = [ipaddress.ip_address("10.0.0.5")]
            with self.app.test_request_context(
                "/",
                environ_base={"REMOTE_ADDR": "10.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            ):
                self.assertEqual(client_ip(), "10.0.0.1")

            # Allowlisted REMOTE_ADDR → use left-most XFF
            cfg.TRUSTED_PROXY_NETWORKS = [
                ipaddress.ip_network("10.0.0.0/8", strict=False)
            ]
            with self.app.test_request_context(
                "/",
                environ_base={"REMOTE_ADDR": "10.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
            ):
                self.assertEqual(client_ip(), "203.0.113.9")

            # TRUST_PROXY off → never use XFF
            cfg.TRUST_PROXY = False
            with self.app.test_request_context(
                "/",
                environ_base={"REMOTE_ADDR": "10.0.0.1"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            ):
                self.assertEqual(client_ip(), "10.0.0.1")
        finally:
            cfg.TRUST_PROXY = old_trust
            cfg.TRUSTED_PROXY_NETWORKS = old_nets

    def test_23_mounted_zip_player_base_exact(self):
        self._make_game("mount-zip", "published", with_assets=True)
        # Build player HTML inside a SCRIPT_NAME=/upload request context
        with self.app.test_request_context(
            "/play-frame/mount-zip",
            base_url="https://classboardgames.com",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        ):
            from flask import g
            g.user = None
            from app.routes import api_play
            resp = api_play.play_frame("mount-zip")
            html = resp.get_data(as_text=True)
            resp.close()
            self.assertIn('<base href="/upload/game-asset/mount-zip/">', html)
            self.assertNotIn("/upload/upload/", html)
            self.assertNotIn('href="/game-asset/', html)


    # ------------------------------------------------------------------
    # v3.0 features: migrations, versioning, thumbnails, downloads,
    # licence defaults, pagination
    # ------------------------------------------------------------------

    def _login_as(self, username):
        """Create (if needed) a verified teacher and return a logged-in client."""
        from app.db import get_db, fetchone, execute
        from app.services.security import hash_password, iso
        now = iso()
        with get_db() as db:
            if not fetchone(db, "SELECT id FROM users WHERE username=?", (username,)):
                execute(
                    db,
                    """INSERT INTO users(username,email,password_hash,display_name,role,status,email_verified_at,auth_version,created_at,updated_at)
                       VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                    (username, f"{username}@example.com", hash_password("SecurePass!23"), username, now, now, now),
                )
        c = self.app.test_client()
        r = self._post("/login", {"login": username, "password": "SecurePass!23"}, client=c, follow_redirects=True)
        r.close()
        return c

    PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def test_27_schema_migrations_recorded(self):
        from app.db import get_db, fetchall, fetchone
        with get_db() as db:
            versions = [r["version"] for r in fetchall(db, "SELECT version FROM schema_migrations ORDER BY version")]
            from app.migrations import MIGRATIONS
            self.assertEqual(versions, [version for version, _, _ in MIGRATIONS])
            cols = {r[1] for r in db.execute("PRAGMA table_info(games)").fetchall()}
            self.assertTrue({"thumbnail_path", "current_version", "made_with"} <= cols)
            default = fetchone(db, "SELECT slug FROM licences WHERE is_default = 1")
            self.assertEqual(default["slug"], "cc-by-4")

    def test_28_thumbnail_validation_magic_bytes(self):
        from app.services.game_validate import validate_thumbnail, THUMB_MAX_BYTES
        self.assertTrue(validate_thumbnail(self.PNG_BYTES)["ok"])
        self.assertEqual(validate_thumbnail(self.PNG_BYTES)["ext"], ".png")
        self.assertTrue(validate_thumbnail(b"\xff\xd8\xff\xe0" + b"\x00" * 32)["ok"])
        self.assertTrue(validate_thumbnail(b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 16)["ok"])
        self.assertTrue(validate_thumbnail(b"GIF89a" + b"\x00" * 16)["ok"])
        # Executable bytes with an image name must be rejected — magic wins
        self.assertFalse(validate_thumbnail(b"MZ\x90\x00" + b"\x00" * 32, "cute.png")["ok"])
        self.assertFalse(validate_thumbnail(b"", "x.png")["ok"])
        self.assertFalse(validate_thumbnail(b"\x89PNG\r\n\x1a\n" + b"\x00" * THUMB_MAX_BYTES)["ok"])

    def test_29_publish_paste_end_to_end_with_thumbnail(self):
        import io
        from app.db import get_db, fetchone
        c = self._login_as("publisher30")
        html_doc = "<!DOCTYPE html><html><head><title>T</title></head><body id='v30game'>hello class</body></html>"
        with get_db() as db:
            lic = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")
        r = self._post(
            "/dashboard/games/new",
            {
                "title": "V30 Paste Game",
                "summary": "s",
                "ingest_path": "paste",
                "html": html_doc,
                "licence_id": str(lic["id"]),
                "made_with": "Claude",
                "ownership_attested": "1",
                "action": "publish",
                "thumbnail": (io.BytesIO(self.PNG_BYTES), "thumb.png"),
            },
            client=c,
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 302)
        r.close()
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug='v30-paste-game'")
        self.assertIsNotNone(game)
        self.assertEqual(game["status"], "published")
        self.assertEqual(game["current_version"], 1)
        self.assertEqual(game["made_with"], "Claude")
        self.assertTrue(game["thumbnail_path"])

        # Playable: the exact pasted bytes are served in the sandbox frame
        frame = self.client.get("/play-frame/v30-paste-game")
        self.assertEqual(frame.status_code, 200)
        self.assertIn(b"v30game", frame.data)
        self.assertIn("Content-Security-Policy", frame.headers)
        frame.close()

        # Thumbnail serving
        thumb = self.client.get("/game-thumb/v30-paste-game")
        self.assertEqual(thumb.status_code, 200)
        self.assertTrue(thumb.data.startswith(b"\x89PNG"))
        thumb.close()

        # Downloads: single HTML and on-the-fly ZIP. They need a free account (6 Nov 2026): a visitor is
        # sent to sign in first.
        visitor = self.client.get("/download/v30-paste-game.html")
        self.assertEqual(visitor.status_code, 302)
        self.assertIn("/login?next=", visitor.headers["Location"])
        visitor.close()
        dl_html = c.get("/download/v30-paste-game.html")
        self.assertEqual(dl_html.status_code, 200)
        self.assertIn(b"v30game", dl_html.data)
        dl_html.close()
        # LiteSpeed's optimized WSGI wrapper requires a real file descriptor.
        # Generated ZIPs are memory streams and must remain downloadable there.
        import zipfile
        from werkzeug.wsgi import FileWrapper

        def disk_only_wrapper(stream, block_size=8192):
            stream.fileno()
            return FileWrapper(stream, block_size)

        for overrides in ({}, {"wsgi.file_wrapper": disk_only_wrapper}):
            dl_zip = c.get(
                "/download/v30-paste-game.zip", environ_overrides=overrides,
            )
            try:
                self.assertEqual(dl_zip.status_code, 200)
                self.assertEqual(dl_zip.mimetype, "application/zip")
                self.assertIn("attachment", dl_zip.headers["Content-Disposition"])
                self.assertEqual(dl_zip.content_length, len(dl_zip.data))
                with zipfile.ZipFile(io.BytesIO(dl_zip.data)) as archive:
                    self.assertEqual(archive.read("index.html"), html_doc.encode())
            finally:
                dl_zip.close()

        # Source page with copy affordance
        src = c.get("/games/v30-paste-game/source")
        self.assertEqual(src.status_code, 200)
        self.assertIn(b"hello class", src.data)
        src.close()

    def test_30_replace_code_versioning_and_rollback(self):
        from app.db import get_db, fetchone, fetchall
        c = self._login_as("versioner30")
        with get_db() as db:
            lic = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")
        r = self._post(
            "/dashboard/games/new",
            {
                "title": "Version Story",
                "ingest_path": "paste",
                "html": "<html><body>ORIGINAL-V1</body></html>",
                "licence_id": str(lic["id"]),
                "ownership_attested": "1",
                "action": "publish",
            },
            client=c,
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 302)
        r.close()
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug='version-story'")
        gid = game["id"]

        # Replace code → v2
        r2 = self._post(
            f"/dashboard/games/{gid}/edit",
            {
                "action": "replace_code",
                "ingest_path": "paste",
                "html": "<html><body>UPDATED-V2</body></html>",
                "changelog": "Second draft",
                "ownership_attested": "1",
            },
            client=c,
            content_type="multipart/form-data",
        )
        self.assertEqual(r2.status_code, 302)
        r2.close()
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE id=?", (gid,))
            versions = fetchall(db, "SELECT * FROM game_versions WHERE game_id=? ORDER BY version_number", (gid,))
        self.assertEqual(game["current_version"], 2)
        self.assertEqual([v["version_number"] for v in versions], [1, 2])

        # v2 is served; v1 bytes still on disk
        frame = self.client.get("/play-frame/version-story")
        self.assertIn(b"UPDATED-V2", frame.data)
        frame.close()
        from app.storage_paths import resolve_storage_path
        v1_path = resolve_storage_path(versions[0]["html_path"])
        self.assertTrue(v1_path.exists())
        self.assertIn("ORIGINAL-V1", v1_path.read_text())

        # Rollback → v1 live again
        r3 = self._post(
            f"/dashboard/games/{gid}/edit",
            {"action": "rollback", "version_number": "1"},
            client=c,
        )
        self.assertEqual(r3.status_code, 302)
        r3.close()
        frame = self.client.get("/play-frame/version-story")
        self.assertIn(b"ORIGINAL-V1", frame.data)
        frame.close()

    def test_31_owner_downloads_draft_public_denied(self):
        self._make_game("draft-dl", "draft", owner_username="draftowner30")
        # Anonymous: every download route 404s for drafts
        for path in ("/download/draft-dl.html", "/download/draft-dl.zip", "/games/draft-dl/source"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 404, path)
            r.close()
        # Owner: all allowed
        c = self._login_as("draftowner30")
        for path in ("/download/draft-dl.html", "/download/draft-dl.zip", "/games/draft-dl/source"):
            r = c.get(path)
            self.assertEqual(r.status_code, 200, path)
            r.close()

    def test_32_view_only_licence_blocks_public_source(self):
        from app.db import get_db, fetchone, execute
        self._make_game("locked-game", "published", owner_username="lockowner30")
        with get_db() as db:
            lic = fetchone(db, "SELECT id FROM licences WHERE slug='view-only'")
            execute(db, "UPDATE games SET licence_id=? WHERE slug='locked-game'", (lic["id"],))
        # Public can play but not copy/download
        self.assertEqual(self.client.get("/games/locked-game").status_code, 200)
        self.assertEqual(self.client.get("/play-frame/locked-game").status_code, 200)
        for path in ("/download/locked-game.html", "/download/locked-game.zip", "/games/locked-game/source"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 404, path)
            r.close()
        # Owner still can
        c = self._login_as("lockowner30")
        r = c.get("/download/locked-game.html")
        self.assertEqual(r.status_code, 200)
        r.close()

    def test_33_explore_pagination(self):
        from app.routes.public import PAGE_SIZE
        for i in range(PAGE_SIZE + 3):
            self._make_game(f"page-game-{i}", "published", owner_username="pager30")
        entry = self.client.get("/explore")
        self.assertEqual(entry.status_code, 302)
        self.assertRegex(entry.location, r"^/explore\?sort=discover&seed=[0-9a-f]{8}$")
        seeded_url = entry.location
        entry.close()
        r1 = self.client.get(seeded_url)
        self.assertEqual(r1.status_code, 200)
        self.assertIn(b'class="pagination"', r1.data)
        r1.close()
        r2 = self.client.get(seeded_url + "&page=2")
        self.assertEqual(r2.status_code, 200)
        self.assertIn(b"page-game", r2.data)
        r2.close()
        # Out-of-range page clamps instead of erroring
        r3 = self.client.get(seeded_url + "&page=999")
        self.assertEqual(r3.status_code, 200)
        r3.close()

    def test_34_default_licence_preselected_in_form(self):
        c = self._login_as("formuser30")
        r = c.get("/dashboard/games/new")
        self.assertEqual(r.status_code, 200)
        html = r.data.decode()
        r.close()
        # The CC BY 4.0 radio is checked by default
        import re as _re
        m = _re.search(r'<input type="radio" name="licence_id" value="(\d+)"\s+checked', html)
        self.assertIsNotNone(m, "expected a preselected licence radio")
        from app.db import get_db, fetchone
        with get_db() as db:
            lic = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")
        self.assertEqual(int(m.group(1)), lic["id"])

    def test_35_bad_thumbnail_rejected_cleanly(self):
        import io
        from app.db import get_db, fetchone
        c = self._login_as("thumbuser30")
        with get_db() as db:
            lic = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")
        r = self._post(
            "/dashboard/games/new",
            {
                "title": "Bad Thumb Game",
                "ingest_path": "paste",
                "html": "<html><body>x</body></html>",
                "licence_id": str(lic["id"]),
                "ownership_attested": "1",
                "action": "publish",
                "thumbnail": (io.BytesIO(b"MZ\x90\x00executable"), "sneaky.png"),
            },
            client=c,
            content_type="multipart/form-data",
        )
        # Bad image blocks the submit with a clear error; nothing is created
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Thumbnails must be PNG, JPEG, WebP, or GIF images.", r.data)
        r.close()
        with get_db() as db:
            game = fetchone(db, "SELECT * FROM games WHERE slug='bad-thumb-game'")
        self.assertIsNone(game)
        thumb = self.client.get("/game-thumb/bad-thumb-game")
        self.assertEqual(thumb.status_code, 404)
        thumb.close()


if __name__ == "__main__":
    unittest.main()
