"""Members-only games: the owner's Game carousel (the owner's rules, 6 Nov 2026).

The carousel games stay listed for everyone, but only signed-in teachers can play them, standalone or in
the Class Cup, and nobody except their owner and admins can download them, read their code or remix them.
Ordinary games stay free to search and play for everyone; downloading them and reading their code needs a
free account (owners and staff keep their own access).

A signed-in teacher's play page carries a short-lived bootstrap that the Portal exchanges for a signed
handle plus a separate HttpOnly cookie, like a draft preview. The cookie is bound to the teacher's live
sign-in. The slug-only player refuses carousel games for everyone. Synthetic games and accounts only.
"""
import html as html_module
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CSRF = "members-only-fixture-csrf-token-0123456789"
REVIVAL = ROOT / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node") or "/usr/local/bin/node"


def _fresh_env(storage):
    os.environ.update({
        "STORAGE_ROOT": storage,
        "DATABASE_PATH": str(Path(storage) / "members-only.sqlite3"),
        "SECRET_KEY": "members-only-unit-test-key-32chars!!!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "PLAYER_FRAME_ANCESTORS": "",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "MAIL_ENABLED": "0",
        "PUBLISH_MODE": "instant",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "CBG_SKIP_DOTENV": "1",
        "DATABASE_URL": "",
        "STORAGE_BACKEND": "local",
        "LEGACY_STORAGE_ROOTS": "",
        "TRUST_PROXY": "0",
        "PORTAL_ORIGIN": "",
        "CBG_ENVIRONMENT": "production",
        "PLAYER_PREVIEW_TOKEN_TTL": "300",
        "PLAYER_MEMBER_BOOTSTRAP_TTL": "1800",
        "PLAYER_MEMBER_SESSION_TTL": "10800",
    })
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]


class MembersOnlyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = mock.patch.dict(os.environ, {})
        cls._env.start()
        cls.addClassCleanup(cls._env.stop)
        # Other test modules keep the app modules they imported at discovery; put them back afterwards.
        cls._previous_modules = {name: module for name, module in sys.modules.items()
                                 if name == "app" or name.startswith("app.")}
        cls.addClassCleanup(cls._restore_modules)
        cls._tmp = tempfile.TemporaryDirectory(prefix="cbg-members-only-")
        cls.addClassCleanup(cls._tmp.cleanup)
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        cls.ids = {}
        for username, role in (("cup_owner", "teacher"), ("teacher", "teacher"), ("other_teacher", "teacher"),
                               ("moderator", "moderator"), ("operator", "admin")):
            cls.ids[username] = cls._create_user(username, role)
        cls.locked = cls._create_game("cup-locked", "published", "cup_owner")
        cls.open = cls._create_game("open-game", "published", "teacher")
        cls.draft = cls._create_game("cup-draft", "draft", "cup_owner")
        cls.second = cls._create_game("cup-second", "published", "cup_owner")
        cls._carousel(cls.locked, True)
        cls._carousel(cls.draft, True)
        cls._carousel(cls.second, True)

    @classmethod
    def _restore_modules(cls):
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        sys.modules.update(cls._previous_modules)

    @classmethod
    def _create_user(cls, username, role):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        with get_db() as db:
            execute(db, """INSERT INTO users(username,email,password_hash,display_name,role,status,
                email_verified_at,auth_version,created_at,updated_at) VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                    (username, f"{username}@example.test", hash_password("SecurePass!23"), username, role,
                     now, now, now))
            return fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))["id"]

    @classmethod
    def _create_game(cls, slug, status, username):
        """A package game: an entry page, a script, a second HTML page and an SVG."""
        from app.db import execute, fetchone, get_db
        from app.services.security import iso

        now = iso()
        public_id = secrets.token_hex(10)
        game_dir = cls.storage / "games" / public_id / "v1"
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "index.html").write_text(
            "<!doctype html><html><head><script src='game.js'></script></head>"
            "<body><a href='extra.html'>Next</a></body></html>", encoding="utf-8")
        (game_dir / "extra.html").write_text("<html><body>two</body></html>", encoding="utf-8")
        (game_dir / "active.svg").write_text(
            "<svg xmlns='http://www.w3.org/2000/svg'><text>cup</text></svg>", encoding="utf-8")
        (game_dir / "game.js").write_text("window.gameLoaded=true", encoding="utf-8")
        with get_db() as db:
            licence = fetchone(db, "SELECT id FROM licences WHERE allows_copy = 1 AND allows_remix = 1 LIMIT 1")
            execute(db, """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,
                licence_id,ingest_path,ownership_attested,current_version,published_at,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?, 'static_zip',1,1,?,?,?)""",
                    (public_id, slug, cls.ids[username], slug.replace("-", " ").title(), "members-only test",
                     "members-only test", status, licence["id"], now if status == "published" else None, now, now))
            game = dict(fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,)))
            execute(db, """INSERT INTO game_versions(game_id,version_number,changelog,html_path,
                playable_entry,file_count,byte_size,validation_json,created_at,created_by)
                VALUES (?,1,'initial',?,'index.html',4,500,'{}',?,?)""",
                    (game["id"], (game_dir / "index.html").relative_to(cls.storage).as_posix(), now,
                     cls.ids[username]))
        return game

    @classmethod
    def _carousel(cls, game, on):
        from app.db import execute, get_db
        from app.services.security import iso

        with get_db() as db:
            execute(db, "DELETE FROM game_carousel WHERE game_id = ?", (game["id"],))
            if on:
                execute(db, "INSERT INTO game_carousel (game_id, added_by, added_at) VALUES (?, ?, ?)",
                        (game["id"], cls.ids["operator"], iso()))

    def _sql(self, sql, args=()):
        from app.db import execute, get_db

        with get_db() as db:
            execute(db, sql, args)

    def _value(self, sql, args=()):
        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, sql, args)
        return row[0] if row else None

    def setUp(self):
        from app.services.security import iso

        self.app.config["PLAYER_BASE_URL"] = ""
        self._carousel(self.locked, True)
        self._sql("UPDATE games SET status='published', current_version=1, creation_type='game' WHERE id = ?",
                  (self.locked["id"],))
        marks = ",".join("?" for _ in self.ids)
        self._sql("UPDATE users SET status='active', auth_version=1, email_verified_at=COALESCE(email_verified_at, ?)"
                  " WHERE id IN (" + marks + ")", (iso(), *self.ids.values()))

    def sign_in(self, username):
        from app.services.auth_service import persist_login_session

        client = self.app.test_client()
        with client.session_transaction() as session:
            persist_login_session(session, self.ids[username], auth_version=1, csrf=CSRF)
        return client

    def play_page(self, client, slug="cup-locked"):
        response = client.get(f"/games/{slug}/play")
        self.addCleanup(response.close)
        return response

    def frame_address(self, page):
        found = re.search(r'<iframe[^>]+data-src="([^"]+)"', page.get_data(as_text=True), re.S)
        self.assertIsNotNone(found, page.get_data(as_text=True)[:600])
        return html_module.unescape(found.group(1))

    def open_member_game(self, client, slug="cup-locked"):
        """Play page → bootstrap → frame. Returns (bootstrap path, frame path, asset base path)."""
        bootstrap = self.frame_address(self.play_page(client, slug))
        self.assertTrue(bootstrap.startswith(f"/player-preview/{slug}/"), bootstrap)
        exchange = client.get(bootstrap)
        self.addCleanup(exchange.close)
        self.assertEqual(exchange.status_code, 302)
        frame_path = urlsplit(exchange.headers["Location"]).path
        self.assertTrue(frame_path.startswith(f"/play-frame/{slug}/_preview_session/"), frame_path)
        frame = client.get(frame_path)
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        base = re.search(r'<base href="([^"]+)"', frame.get_data(as_text=True)).group(1)
        return bootstrap, frame_path, urlsplit(base).path

    def status(self, client, path):
        response = client.get(path)
        self.addCleanup(response.close)
        return response.status_code

    # --- Visitors -------------------------------------------------------------------------------------

    def test_visitors_get_the_free_sign_in_card_and_no_game(self):
        anon = self.app.test_client()
        before = self._value("SELECT play_count FROM games WHERE id = ?", (self.locked["id"],))
        page = self.play_page(anon)
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 401)
        self.assertIn("data-sign-in-to-play", body)
        self.assertIn("Sign in to play", body)
        self.assertIn("This game is free for teachers with a Teachers.games account.", body)
        self.assertIn('href="/login?next=/games/cup-locked"', body)
        self.assertIn('href="/register"', body)
        for leak in ("<iframe", "/play-frame/", "/player-preview/", "/game-asset/", 'data-game-activity="/'):
            self.assertNotIn(leak, body)
        self.assertEqual(page.headers["Cache-Control"], "private, no-store")
        self.assertEqual(self._value("SELECT play_count FROM games WHERE id = ?", (self.locked["id"],)), before,
                         "a visitor's look at the card is not a play")
        for path in ("/play-frame/cup-locked", "/game-asset/cup-locked/game.js",
                     "/game-asset/cup-locked/active.svg"):
            self.assertEqual(self.status(anon, path), 404, path)

    def test_the_game_stays_listed_for_visitors(self):
        anon = self.app.test_client()
        detail = anon.get("/games/cup-locked?classic=1")
        self.addCleanup(detail.close)
        body = detail.get_data(as_text=True)
        self.assertEqual(detail.status_code, 200)
        self.assertIn('href="/login?next=/games/cup-locked/play"', body)
        self.assertNotIn("/download/cup-locked", body)
        self.assertNotIn("/games/cup-locked/source", body)
        self.assertNotIn("remix-from", body)
        data = anon.get("/api/library/game/cup-locked").get_json()
        self.assertTrue(data["members_only"])
        self.assertFalse(data["allows_copy"])
        self.assertFalse(data["allows_remix"])
        cards = anon.get("/api/library/catalogue?q=").get_json()["games"]
        flags = {card["slug"]: card.get("members_only") for card in cards}
        self.assertTrue(flags["cup-locked"])
        self.assertIsNone(flags["open-game"], "ordinary cards carry no flag")
        suggest = anon.get("/api/library/suggest?q=cup").get_json()["games"]
        self.assertTrue(next(item for item in suggest if item["slug"] == "cup-locked")["members_only"])

    # --- Signed-in teachers ---------------------------------------------------------------------------

    def test_signed_in_teachers_play_through_their_own_pass(self):
        teacher = self.sign_in("teacher")
        before = self._value("SELECT play_count FROM games WHERE id = ?", (self.locked["id"],))
        page = self.play_page(teacher)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self._value("SELECT play_count FROM games WHERE id = ?", (self.locked["id"],)), before + 1)
        bootstrap = self.frame_address(page)
        noscript = re.search(r"<noscript>.*?src=\"([^\"]+)\"", page.get_data(as_text=True), re.S).group(1)
        self.assertTrue(html_module.unescape(noscript).startswith("/player-preview/cup-locked/"))
        exchange = teacher.get(bootstrap)
        self.addCleanup(exchange.close)
        self.assertEqual(exchange.status_code, 302)
        self.assertEqual(exchange.headers["Cache-Control"], "private, no-store")
        self.assertEqual(exchange.headers["Referrer-Policy"], "no-referrer")
        cookie = next(value for value in exchange.headers.getlist("Set-Cookie") if "cbg_player_member_v1=" in value)
        for attribute in ("HttpOnly", "Secure", "SameSite=None", "Path=/", "Max-Age=10800"):
            self.assertIn(attribute, cookie, "a loopback host is secure, so a game can reload itself here too")
        self.assertNotIn("Domain=", cookie)
        frame_path = urlsplit(exchange.headers["Location"]).path
        frame = teacher.get(frame_path)
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        self.assertIsNone(frame.headers.get("Set-Cookie"))
        csp = frame.headers["Content-Security-Policy"]
        self.assertTrue(csp.startswith("sandbox allow-scripts allow-pointer-lock allow-forms;"), csp)
        self.assertIn("form-action 'none';", csp)
        self.assertIn("script-src 'unsafe-inline' 'self' https:", csp, "published games keep their HTTPS files")
        self.assertIn("connect-src 'none'", csp)
        self.assertEqual(frame.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(frame.headers["Cache-Control"], "no-store")
        base = urlsplit(re.search(r'<base href="([^"]+)"', frame.get_data(as_text=True)).group(1)).path
        self.assertTrue(base.startswith("/game-asset/cup-locked/_preview_session/"), base)
        anon = self.app.test_client()
        self.assertEqual(self.status(anon, base + "game.js"), 200, "assets load from the opaque origin by handle")
        self.assertEqual(self.status(anon, base + "extra.html"), 415, "HTML is never an asset")
        svg = anon.get(base + "active.svg")
        self.addCleanup(svg.close)
        self.assertEqual(svg.status_code, 200)
        self.assertIn("script-src 'none'", svg.headers["Content-Security-Policy"])
        for path in ("/play-frame/cup-locked", "/game-asset/cup-locked/game.js"):
            self.assertEqual(self.status(teacher, path), 404, "the slug-only player refuses it, signed in too")

    def test_the_pass_belongs_to_one_teacher_and_one_game(self):
        teacher, other = self.sign_in("teacher"), self.sign_in("other_teacher")
        bootstrap, frame_path, base = self.open_member_game(teacher)
        anon = self.app.test_client()
        self.assertEqual(self.status(other, bootstrap), 404, "another teacher cannot exchange it")
        self.assertEqual(self.status(anon, bootstrap), 404, "nor can a visitor")
        self.assertEqual(self.status(anon, frame_path), 404, "a copied frame address needs the cookie")
        self.open_member_game(other)
        self.assertEqual(self.status(other, frame_path), 404, "another teacher's own cookie does not fit")
        handle = frame_path.rsplit("/", 1)[1]
        self.assertEqual(self.status(teacher, f"/play-frame/open-game/_preview_session/{handle}"), 404)
        self.assertEqual(self.status(anon, f"/game-asset/open-game/_preview_session/{handle}/game.js"), 404)
        with mock.patch.dict(self.app.config, {"SESSION_COOKIE_SECURE": False}):
            stolen = self.app.test_client()
            stolen.set_cookie("cbg_player_preview_v1", teacher.get_cookie("cbg_player_member_v1").value)
            self.assertEqual(self.status(stolen, frame_path), 404, "the draft cookie name never carries it")
        # Draft and members-only values are never swapped: the draft's own owner preview stays a draft.
        owner = self.sign_in("cup_owner")
        draft_page = self.play_page(owner, "cup-draft")
        draft_bootstrap = self.frame_address(draft_page)
        self.assertEqual(self.status(owner, bootstrap.replace("cup-locked", "cup-draft", 1)), 404)
        draft_exchange = owner.get(draft_bootstrap)
        self.addCleanup(draft_exchange.close)
        draft_frame = urlsplit(draft_exchange.headers["Location"]).path
        draft = owner.get(draft_frame)
        self.addCleanup(draft.close)
        self.assertEqual(draft.status_code, 200)
        self.assertIn("script-src 'unsafe-inline' 'self' 'unsafe-eval';", draft.headers["Content-Security-Policy"],
                      "drafts keep blocking remote files")
        self.assertEqual(self.status(owner, draft_frame.replace("cup-draft", "cup-locked", 1)), 404)

    def test_signing_out_a_password_change_or_a_suspension_stops_reopening(self):
        teacher, other_board = self.sign_in("teacher"), self.sign_in("teacher")
        _bootstrap, frame_path, _base = self.open_member_game(teacher)
        _other_bootstrap, other_frame, _other_base = self.open_member_game(other_board)
        cookie = teacher.get_cookie("cbg_player_member_v1").value
        logout = teacher.post("/logout", data={"csrf_token": CSRF})
        self.addCleanup(logout.close)
        self.assertEqual(logout.status_code, 302)
        cleared = [value for value in logout.headers.getlist("Set-Cookie") if "cbg_player_member_v1=" in value]
        self.assertTrue(cleared and ("Max-Age=0" in cleared[0] or "expires=Thu, 01 Jan 1970" in cleared[0]), cleared)
        replay = self.app.test_client()
        replay.set_cookie("cbg_player_member_v1", cookie)
        self.assertEqual(self.status(replay, frame_path), 404, "the sign-in it was bound to has ended")
        self.assertEqual(self.status(other_board, other_frame), 200, "the teacher's other sign-in still plays")

        for change in ("UPDATE users SET auth_version = 2 WHERE id = ?", "UPDATE users SET status = 'suspended' WHERE id = ?"):
            self.setUp()
            teacher = self.sign_in("teacher")
            _bootstrap, frame_path, _base = self.open_member_game(teacher)
            self._sql(change, (self.ids["teacher"],))
            self.assertEqual(self.status(teacher, frame_path), 404, change)

    def test_leaving_the_carousel_a_new_version_or_unpublishing_revokes_the_pass(self):
        teacher = self.sign_in("teacher")
        _bootstrap, frame_path, base = self.open_member_game(teacher)
        anon = self.app.test_client()
        self._carousel(self.locked, False)
        self.assertEqual(self.status(teacher, frame_path), 404)
        self.assertEqual(self.status(anon, base + "game.js"), 404)
        self.assertEqual(self.status(anon, "/play-frame/cup-locked"), 200, "an ordinary published game again")
        self.assertEqual(self.play_page(anon).status_code, 200)
        self.assertTrue(self.frame_address(self.play_page(anon)).startswith("/play-frame/cup-locked"))
        self._carousel(self.locked, True)
        _bootstrap, frame_path, base = self.open_member_game(teacher)
        self._sql("UPDATE games SET current_version = 2 WHERE id = ?", (self.locked["id"],))
        self.assertEqual(self.status(teacher, frame_path), 404)
        self.assertEqual(self.status(anon, base + "game.js"), 404)
        self._sql("UPDATE games SET current_version = 1, status = 'unpublished' WHERE id = ?", (self.locked["id"],))
        self.assertEqual(self.status(teacher, frame_path), 404)
        self.assertEqual(self.status(anon, base + "game.js"), 404)

    def test_the_bootstrap_and_the_pass_expire(self):
        teacher = self.sign_in("teacher")
        issued_at = int(time.time())
        with mock.patch("itsdangerous.timed.time.time", return_value=issued_at):
            bootstrap = self.frame_address(self.play_page(teacher))
            _same, frame_path, base = self.open_member_game(teacher)
        with mock.patch("itsdangerous.timed.time.time", return_value=issued_at + 1801):
            self.assertEqual(self.status(teacher, bootstrap), 404, "the page's address lasts 30 minutes")
            self.assertEqual(self.status(teacher, frame_path), 200, "an opened game lasts a lesson")
        with mock.patch("itsdangerous.timed.time.time", return_value=issued_at + 10801):
            self.assertEqual(self.status(teacher, frame_path), 404)
            self.assertEqual(self.status(self.app.test_client(), base + "game.js"), 404)

    def test_https_pass_cookie_is_host_bound_and_survives_a_reload_from_the_sandbox(self):
        """A game's own reload starts in its opaque origin: only SameSite=None (with Secure) is sent then."""
        with mock.patch.dict(self.app.config, {"SESSION_COOKIE_SECURE": True}):
            teacher = self.sign_in("teacher")
            page = teacher.get("/games/cup-locked/play", base_url="https://localhost")
            self.addCleanup(page.close)
            exchange = teacher.get(self.frame_address(page), base_url="https://localhost")
            self.addCleanup(exchange.close)
            self.assertEqual(exchange.status_code, 302)
            cookie = next(value for value in exchange.headers.getlist("Set-Cookie") if "cbg_player_member_v1" in value)
            self.assertTrue(cookie.startswith("__Host-cbg_player_member_v1="), cookie)
            for attribute in ("Secure", "HttpOnly", "SameSite=None", "Path=/"):
                self.assertIn(attribute, cookie)
            self.assertNotIn("Domain=", cookie)
            frame_path = urlsplit(exchange.headers["Location"]).path
            self.assertEqual(teacher.get(frame_path, base_url="https://localhost").status_code, 200)
            unprefixed = self.app.test_client()
            unprefixed.set_cookie("cbg_player_member_v1", teacher.get_cookie("__Host-cbg_player_member_v1").value)
            self.assertEqual(unprefixed.get(frame_path, base_url="https://localhost").status_code, 404,
                             "a copy under the unprefixed name cannot authorize")
        from app.routes.api_play import _member_cookie_policy

        with mock.patch.dict(self.app.config, {"SESSION_COOKIE_SECURE": False}):
            for base, expected in (("http://localhost", (True, "None")), ("http://127.0.0.1:5000", (True, "None")),
                                   ("http://[::1]:8080", (True, "None")), ("http://board.localhost", (True, "None")),
                                   ("http://board.example", (False, "Lax")), ("http://192.168.1.20", (False, "Lax"))):
                with self.app.test_request_context("/", base_url=base):
                    self.assertEqual(_member_cookie_policy(), expected, base)

    def test_a_missing_carousel_table_fails_closed(self):
        """scripts/rollback_carousel_table.py drops the table only after a code rollback: this code never
        reads a missing table as "nothing is members only"."""
        self._sql("ALTER TABLE game_carousel RENAME TO game_carousel_away")
        try:
            for path in ("/play-frame/cup-locked", "/play-frame/open-game", "/games/cup-locked/play",
                         "/download/cup-locked.zip"):
                try:
                    response = self.app.test_client().get(path)
                except Exception:
                    continue  # Portal pages raise in tests; the player answers its fixed error instead.
                self.addCleanup(response.close)
                self.assertGreaterEqual(response.status_code, 400, path)
                self.assertNotIn(b"gameLoaded", response.data, path)
        finally:
            self._sql("ALTER TABLE game_carousel_away RENAME TO game_carousel")
        self.assertEqual(self.status(self.app.test_client(), "/play-frame/cup-locked"), 404)

    def test_a_play_page_left_open_too_long_fetches_a_fresh_address(self):
        """The classic page draws its frame address once (the no-script copy reuses it) and says how long a
        bootstrap lasts, so Play pressed later reloads the page instead of opening a dead frame."""
        page = self.play_page(self.sign_in("teacher")).get_data(as_text=True)
        data_src = html_module.unescape(re.search(r'data-src="([^"]+)"', page).group(1))
        noscript = html_module.unescape(re.search(r"<noscript>.*?src=\"([^\"]+)\"", page, re.S).group(1))
        self.assertEqual(data_src, noscript, "one bootstrap per page")
        self.assertIn('data-max-age="1800"', page)
        draft = self.play_page(self.sign_in("cup_owner"), "cup-draft").get_data(as_text=True)
        self.assertIn('data-max-age="300"', draft, "a draft preview's bootstrap lasts five minutes")
        public = self.play_page(self.app.test_client(), "open-game").get_data(as_text=True)
        self.assertNotIn("data-max-age", public, "the slug-only player never expires")
        script = (ROOT / "app/static/js/game-activity.js").read_text(encoding="utf-8")
        self.assertIn("const maxAge=Number(frame?.dataset.maxAge||0);", script)
        self.assertIn("performance.now()-loadedAt>Math.max(maxAge-60,0)*1000){location.reload();return;}", script)

    def test_no_player_address_is_made_for_a_visitor(self):
        """The play page answers visitors before any address is made; the helper itself never makes one."""
        from flask import g
        from app.services.player_security import player_frame_url

        with self.app.test_request_context("/games/cup-locked/play"):
            g.user = None
            self.assertEqual(player_frame_url(self.locked), "")
            self.assertTrue(player_frame_url(self.open).startswith("/play-frame/open-game"))

    def test_several_carousel_games_keep_reloading_in_one_browser_until_another_teacher_signs_in(self):
        """The frame cookie carries a key for this browser, not one game: tabs and the Cup's next game keep
        "Play again" working. Another teacher signing in on the same board gets a new key."""
        import itsdangerous
        from app.services.auth_service import persist_login_session

        teacher = self.sign_in("teacher")
        _first, frame_one, _ = self.open_member_game(teacher, "cup-locked")
        _second, frame_two, _ = self.open_member_game(teacher, "cup-second")
        self.assertEqual(self.status(teacher, frame_one), 200, "the first game still reloads")
        self.assertEqual(self.status(teacher, frame_two), 200)
        handles = [itsdangerous.URLSafeTimedSerializer(self.app.secret_key, salt="classboard-games/player-member-handle/v1")
                   .loads(path.rsplit("/", 1)[1]) for path in (frame_one, frame_two)]
        for payload in handles:
            self.assertFalse({"viewer", "session", "key", "auth_v", "public_id", "owner"} & set(payload), payload)
        self.assertNotEqual(handles[0]["bind"], handles[1]["bind"], "two handles cannot be linked to one browser")
        cookie = teacher.get_cookie("cbg_player_member_v1").value
        self.assertNotIn(frame_one.rsplit("/", 1)[1], cookie)
        with teacher.session_transaction() as session:
            session.clear()
            persist_login_session(session, self.ids["other_teacher"], auth_version=1, csrf=CSRF)
        _third, frame_three, _ = self.open_member_game(teacher, "cup-second")
        self.assertEqual(self.status(teacher, frame_three), 200)
        self.assertEqual(self.status(teacher, frame_one), 404, "the first teacher's games stop opening on this board")
        self.assertEqual(self.status(teacher, frame_two), 404)

    def test_an_unverified_email_or_an_expired_sign_in_stops_reopening(self):
        for change in ("UPDATE users SET email_verified_at = NULL WHERE id = ?",
                       "UPDATE sessions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE user_id = ?"):
            teacher = self.sign_in("teacher")
            _bootstrap, frame_path, _base = self.open_member_game(teacher)
            self._sql(change, (self.ids["teacher"],))
            self.assertEqual(self.status(teacher, frame_path), 404, change)
            self.setUp()

    def test_a_page_from_before_a_password_change_or_after_leaving_the_carousel_is_not_exchanged(self):
        from app.services.auth_service import persist_login_session

        teacher = self.sign_in("teacher")
        bootstrap = self.frame_address(self.play_page(teacher))
        self._sql("UPDATE users SET auth_version = 2 WHERE id = ?", (self.ids["teacher"],))
        again = self.app.test_client()
        with again.session_transaction() as session:
            persist_login_session(session, self.ids["teacher"], auth_version=2, csrf=CSRF)
        self.assertEqual(self.status(again, bootstrap), 404, "signed in again after the change, the old page is dead")
        self.setUp()
        teacher = self.sign_in("teacher")
        bootstrap = self.frame_address(self.play_page(teacher))
        self._carousel(self.locked, False)
        self.assertEqual(self.status(teacher, bootstrap), 404, "no pass for a game that left the carousel")

    def test_signed_in_teachers_see_no_copy_buttons_on_a_carousel_game(self):
        for who, shown in (("teacher", False), ("moderator", False), ("cup_owner", True)):
            body = self.sign_in(who).get("/games/cup-locked?classic=1").get_data(as_text=True)
            for needle in ("/download/cup-locked", "/games/cup-locked/source", "remix-from"):
                self.assertEqual(needle in body, shown, (who, needle))

    def test_lessons_carry_the_flag(self):
        games = self.app.test_client().get("/api/library/lesson?games=cup-locked,open-game").get_json()["games"]
        self.assertEqual({game["slug"]: game["members_only"] for game in games}, {"cup-locked": True, "open-game": False})
        found = self.sign_in("teacher").get("/api/studio/lesson-search?q=cup").get_json()["games"]
        self.assertTrue(next(game for game in found if game["slug"] == "cup-locked")["members_only"],
                        "the lesson builder knows too, for its 'Free for teachers' note")
        cards = self.app.test_client().get("/api/library/catalogue?q=").get_json()["games"]
        card = next(game for game in cards if game["slug"] == "cup-locked")
        self.assertEqual((card["allows_copy"], card["allows_remix"]), (False, False), "cards never offer copying it")

    def test_moderators_never_copy_a_carousel_game_even_while_it_is_unpublished_or_in_review(self):
        for status in ("unpublished", "pending_review"):
            self._sql("UPDATE games SET status = ? WHERE id = ?", (status, self.locked["id"]))
            for who, expected in (("moderator", 404), ("teacher", 404), ("cup_owner", 200), ("operator", 200)):
                client = self.sign_in(who)
                for path in ("/download/cup-locked.zip", "/download/cup-locked.html", "/games/cup-locked/source"):
                    self.assertEqual(self.status(client, path), expected, (status, who, path))
            moderator = self.sign_in("moderator")
            self.assertFalse(moderator.get("/api/studio/game/cup-locked").get_json()["allows_copy"], status)
            self.assertNotIn("/download/cup-locked", moderator.get("/games/cup-locked?classic=1").get_data(as_text=True))

    def test_a_carousel_game_that_opens_elsewhere_tells_visitors_nothing_about_where(self):
        self._sql("""UPDATE game_versions SET runtime_type = 'external_launch',
            external_url = 'https://wordquest-class.example.org/' WHERE game_id = ?""", (self.locked["id"],))
        try:
            anon = self.app.test_client()
            data = anon.get("/api/library/game/cup-locked").get_json()
            self.assertEqual(data["external"], {"type": "external_launch"})
            for path in ("/games/cup-locked?classic=1", "/games/cup-locked/play"):
                response = anon.get(path)
                self.addCleanup(response.close)
                self.assertNotIn("wordquest-class", response.get_data(as_text=True), path)
            studio = self.sign_in("teacher").get("/api/studio/game/cup-locked").get_json()
            self.assertEqual(studio["external"]["host"], "wordquest-class.example.org", "signed-in teachers see where it opens")
        finally:
            self._sql("UPDATE game_versions SET runtime_type = 'hosted', external_url = '' WHERE game_id = ?",
                      (self.locked["id"],))

    def test_a_carousel_game_cannot_be_turned_into_a_link_or_another_kind(self):
        from app.services.security import iso

        owner = self.sign_in("cup_owner")
        message = "This game is in the Game carousel, which only holds games that play on Teachers.games itself."
        edit = f"/dashboard/games/{self.locked['id']}/edit"
        response = owner.post(edit, data={"csrf_token": CSRF, "action": "replace_code", "ingest_path": "external",
                                          "runtime_type": "external_launch", "ownership_attested": "1",
                                          "external_url": "https://wordquest-class.example.org/"})
        self.addCleanup(response.close)
        self.assertIn(message, response.get_data(as_text=True))
        self.assertEqual(self._value("SELECT COUNT(*) FROM game_versions WHERE game_id = ?", (self.locked["id"],)), 1)
        self._sql("""INSERT INTO game_versions(game_id,version_number,changelog,html_path,playable_entry,file_count,
            byte_size,validation_json,created_at,created_by,runtime_type,external_url)
            VALUES (?,2,'external',NULL,'',0,0,'{}',?,?,'external_launch','https://wordquest-class.example.org/')""",
                  (self.locked["id"], iso(), self.ids["cup_owner"]))
        try:
            rollback = owner.post(edit, data={"csrf_token": CSRF, "action": "rollback", "version_number": "2"})
            self.addCleanup(rollback.close)
            self.assertEqual(rollback.status_code, 302)
            self.assertEqual(self._value("SELECT current_version FROM games WHERE id = ?", (self.locked["id"],)), 1)
        finally:
            self._sql("DELETE FROM game_versions WHERE game_id = ? AND version_number = 2", (self.locked["id"],))
        kind = owner.post(edit, data={"csrf_token": CSRF, "action": "save", "title": "Cup Locked", "creation_type": "quiz",
                                      "licence_id": str(self.locked["licence_id"])})
        self.addCleanup(kind.close)
        self.assertIn(message, kind.get_data(as_text=True))
        self.assertEqual(self._value("SELECT creation_type FROM games WHERE id = ?", (self.locked["id"],)), "game")
        self._carousel(self.locked, False)
        allowed = owner.post(edit, data={"csrf_token": CSRF, "action": "save", "title": "Cup Locked", "creation_type": "quiz",
                                         "licence_id": str(self.locked["licence_id"])})
        self.addCleanup(allowed.close)
        self.assertEqual(self._value("SELECT creation_type FROM games WHERE id = ?", (self.locked["id"],)), "quiz",
                         "outside the carousel the owner changes the kind freely")

    def test_the_pass_never_moves_to_the_cookie_less_player_host(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        teacher = self.sign_in("teacher")
        self.assertEqual(urlsplit(self.frame_address(self.play_page(teacher))).netloc, "")
        open_page = self.play_page(self.app.test_client(), "open-game")
        self.assertTrue(self.frame_address(open_page).startswith("https://play.classboardgames.com/play-frame/open-game"))

    # --- Copying -----------------------------------------------------------------------------------------

    def test_downloads_and_code_need_a_free_account(self):
        anon, teacher = self.app.test_client(), self.sign_in("other_teacher")
        for path, back in (("/download/open-game.zip", "/games/open-game"),
                           ("/download/open-game.html", "/games/open-game"),
                           ("/games/open-game/source", "/games/open-game/source")):
            response = anon.get(path)
            self.addCleanup(response.close)
            self.assertEqual(response.status_code, 302, path)
            location = urlsplit(response.headers["Location"])
            self.assertEqual(location.path, "/login")
            self.assertEqual(parse_qs(location.query)["next"], [back])
            self.assertEqual(self.status(teacher, path), 200, path)
        detail = anon.get("/games/open-game?classic=1").get_data(as_text=True)
        self.assertIn("Sign in to download", detail)
        self.assertNotIn("/download/open-game", detail)
        self.assertIn("/download/open-game", teacher.get("/games/open-game?classic=1").get_data(as_text=True))

    def test_carousel_games_are_copied_by_nobody_but_their_owner_and_admins(self):
        paths = ("/download/cup-locked.zip", "/download/cup-locked.html", "/games/cup-locked/source")
        for who, expected in ((None, 404), ("teacher", 404), ("moderator", 404), ("cup_owner", 200), ("operator", 200)):
            client = self.sign_in(who) if who else self.app.test_client()
            for path in paths:
                self.assertEqual(self.status(client, path), expected, (who, path))
        teacher = self.sign_in("teacher")
        remix = teacher.post(f"/dashboard/games/{self.locked['id']}/remix-from", data={"csrf_token": CSRF})
        self.addCleanup(remix.close)
        self.assertEqual(remix.status_code, 404)
        self.assertEqual(self._value("SELECT COUNT(*) FROM games WHERE parent_game_id = ?", (self.locked["id"],)), 0)
        studio = teacher.get("/api/studio/game/cup-locked").get_json()
        self.assertFalse(studio["allows_copy"])
        owner = self.sign_in("cup_owner").get("/api/studio/game/cup-locked").get_json()
        self.assertTrue(owner["allows_copy"], "the owner keeps their own copy rights")

    def test_visitor_play_starts_on_carousel_games_are_not_counted(self):
        receipts = "SELECT COALESCE(SUM(total), 0) FROM game_activity_daily WHERE game_id = ? AND event = 'play_start'"
        for game, counted in ((self.locked, 0), (self.open, 1)):
            anon = self.app.test_client()
            with anon.session_transaction() as session:
                session["_csrf"] = CSRF
            before = self._value(receipts, (game["id"],))
            response = anon.post(f"/api/community/game/{game['slug']}/activity",
                                 data={"event": "play_start", "csrf_token": CSRF})
            self.addCleanup(response.close)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self._value(receipts, (game["id"],)) - before, counted, game["slug"])

    def test_a_signed_in_teacher_following_a_sign_in_link_goes_straight_on(self):
        response = self.sign_in("teacher").get("/login?next=/games/open-game")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.headers["Location"]).path, "/games/open-game")
        unsafe = self.sign_in("teacher").get("/login?next=//elsewhere.example/")
        self.addCleanup(unsafe.close)
        self.assertNotIn("elsewhere.example", unsafe.headers["Location"])

    def test_only_games_that_play_on_classboard_can_join_the_carousel(self):
        from app.db import execute, get_db

        admin = self.sign_in("operator")
        other_kind = self._create_game("cup-storybook", "published", "cup_owner")
        self._sql("UPDATE games SET creation_type = 'storybook' WHERE id = ?", (other_kind["id"],))
        external = self._create_game("cup-elsewhere", "published", "cup_owner")
        with get_db() as db:
            execute(db, """UPDATE game_versions SET runtime_type = 'external_launch', html_path = NULL,
                external_url = 'https://example.org/game' WHERE game_id = ?""", (external["id"],))
        for game in (other_kind, external):
            response = admin.post(f"/admin/games/{game['id']}/status",
                                  data={"carousel": "1", "status": "unpublished", "csrf_token": CSRF})
            self.addCleanup(response.close)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(self._value("SELECT COUNT(*) FROM game_carousel WHERE game_id = ?", (game["id"],)), 0)
            self.assertEqual(self._value("SELECT status FROM games WHERE id = ?", (game["id"],)), "published",
                             "nothing in the refused form is written")
        self._carousel(other_kind, True)
        response = admin.post(f"/admin/games/{other_kind['id']}/status",
                              data={"carousel": "1", "status": "quarantined", "csrf_token": CSRF})
        self.addCleanup(response.close)
        self.assertEqual(self._value("SELECT status FROM games WHERE id = ?", (other_kind["id"],)), "quarantined",
                         "a game already in the carousel is updated in one step")
        self.assertEqual(self._value("SELECT COUNT(*) FROM game_carousel WHERE game_id = ?", (other_kind["id"],)), 1)
        hosted = self._create_game("cup-hosted", "published", "cup_owner")
        response = admin.post(f"/admin/games/{hosted['id']}/status", data={"carousel": "1", "csrf_token": CSRF})
        self.addCleanup(response.close)
        self.assertEqual(self._value("SELECT COUNT(*) FROM game_carousel WHERE game_id = ?", (hosted["id"],)), 1)
        self.assertEqual(self.status(self.app.test_client(), "/play-frame/cup-hosted"), 404)

    def test_the_school_it_html_uses_the_members_only_sentence(self):
        """The no-JS School IT page is what a technician saves or prints; it must not say no login is needed.
        Found by an outside review on 18 Nov 2026 (G-02) and ported here."""
        old = ("Do not disable school filtering or browser security. The hosted player is sandboxed "
               "and does not need a teacher login.")
        new = ("Do not disable school filtering or browser security. The hosted player is sandboxed. "
               "Most games need no teacher login; games marked “Free for teachers” need a signed-in teacher.")
        template = (ROOT / "app/templates/revival/_school_it.html").read_text(encoding="utf-8")
        self.assertIn(new, template)
        self.assertNotIn(old, template)
        catalogs = {path.stem: json.loads(path.read_text(encoding="utf-8"))
                    for path in (REVIVAL / "locales").glob("*.json")}
        with self.app.test_client() as client:
            page = client.get("/school-it?lang=zh-TW")
            body = page.get_data(as_text=True)
            self.assertEqual(page.status_code, 200)
            self.assertNotIn("does not need a teacher login", body)
            self.assertIn(catalogs["zh-TW"][new], body)


def _top_level(name):
    """One top-level function from app.js, as tests/test_home_page.py takes them."""
    match = re.search(r"^(?:async )?function %s\(" % re.escape(name), APP_JS, re.M)
    if not match:
        raise AssertionError(f"function {name} not found in app.js")
    lines = APP_JS[match.start():].split("\n")
    if lines[0].rstrip().endswith("}") and lines[0].count("{") == lines[0].count("}"):
        return lines[0]
    body = []
    for line in lines:
        body.append(line)
        if line == "}":
            return "\n".join(body)
    raise AssertionError(f"function {name} has no closing line")


PAGE_STUBS = r"""
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const text=(key,params={})=>key.replace(/\{(\w+)\}/g,(m,k)=>params[k]??m);
const T=key=>'<span data-t="'+esc(key)+'">'+esc(key)+'</span>';
const A=(key,params={})=>`data-a="${esc(key)}" aria-label="${esc(text(key,params))}"`;
const icon=name=>'<i data-icon="'+name+'"></i>';
const url=(view,args={})=>'/'+view+'/'+(args.id||'');
const ageLabel=v=>v, starBadge=()=>'', creatorLine=()=>'';
const portal='https://classboardgames.com/upload', language='zh-TW';
// Sign-up is open here; with it closed the gate drops its sign-up button (test_signup_closed_invitations).
const signupClosed=false;
let gateCount=0;
const lessonUI={bag:{has:()=>false}};
globalThis.location={pathname:'/upload/games/cup-locked',search:'?from=home'};
const locked={id:1,slug:'cup-locked',title:'Cup',members_only:true,url:'https://classboardgames.com/upload/games/cup-locked'};
const open={id:2,slug:'open-game',title:'Open'};
"""


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class VisitorCardTests(unittest.TestCase):
    """The real app.js functions, run in Node: the card, the ▶, the badge and the sign-in link."""

    def run_page(self, body, *, on_main=False, user=None):
        script = (PAGE_STUBS + f"const onMain={json.dumps(on_main)};\nconst state={{user:{json.dumps(user)}}};\n"
                  + "\n".join(_top_level(name) for name in ("lockedForVisitor", "signInHref", "playGate", "playButton", "bagButton", "gameCover", "card"))
                  + "\n" + body)
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_visitors_see_the_badge_and_a_play_button_that_opens_the_card(self):
        out = self.run_page("""console.log(JSON.stringify({locked:lockedForVisitor(locked),open:lockedForVisitor(open),
            card:card(locked),openCard:card(open),button:playButton(locked,'card-play'),openButton:playButton(open,'card-play'),
            gate:playGate(locked,'cover'),sheet:playGate(locked,'sheet'),compact:playGate(locked,'compact'),
            frame:playGate(locked,'frame')}));""")
        self.assertTrue(out["locked"])
        self.assertFalse(out["open"])
        self.assertIn('<span class="card-free"><i data-icon="trophy"></i><span data-t="Free for teachers">', out["card"])
        self.assertNotIn("card-free", out["openCard"])
        self.assertIn('data-locked="1"', out["button"])
        self.assertNotIn("data-locked", out["openButton"])
        gate = out["gate"]
        self.assertIn('href="https://classboardgames.com/upload/login?next=%2Fupload%2Fgames%2Fcup-locked%3Ffrom%3Dhome'
                      '&amp;lang=zh-TW"', gate, "back to the same page after signing in")
        self.assertIn('href="https://classboardgames.com/upload/register?lang=zh-TW"', gate)
        found = re.search(r'role="group" aria-labelledby="(play-gate-\d+)"', gate)
        self.assertIsNotNone(found, gate)
        self.assertIn(f'<p class="play-gate-title" id="{found.group(1)}"><span data-t="Sign in to play">', gate,
                      "over the game page's picture the title is no heading: the page's h1 comes later")
        self.assertIn("play-gate-mark", gate)
        self.assertRegex(out["sheet"], r'<h2 id="play-gate-\d+"><span data-t="Sign in to play">', "the sheet's own heading")
        self.assertRegex(out["compact"], r'<h3 id="play-gate-\d+"><span data-t="Sign in to play">',
                         "inside a lesson step it is a sub-heading")
        self.assertNotIn("play-gate-mark", out["compact"])
        self.assertIn('<p class="play-gate-title"', out["frame"])
        ids = re.findall(r'aria-labelledby="(play-gate-\d+)"', gate + out["sheet"] + out["compact"] + out["frame"])
        self.assertEqual(len(set(ids)), 4, "every card labels itself with its own id")

    def test_signed_in_teachers_get_no_badge_and_the_main_site_lets_the_portal_answer(self):
        signed = self.run_page("console.log(JSON.stringify({locked:lockedForVisitor(locked),card:card(locked)}));",
                               user={"id": 3})
        self.assertFalse(signed["locked"])
        self.assertNotIn("card-free", signed["card"])
        main = self.run_page("""console.log(JSON.stringify({locked:lockedForVisitor(locked),card:card(locked),
            gate:playGate(locked,'cover'),button:playButton(locked,'card-play')}));""", on_main=True)
        self.assertFalse(main["locked"], "the main site never knows who is signed in, so it asks the Portal")
        self.assertIn("card-free", main["card"])
        self.assertIn("login?next=%2Fupload%2Fgames%2Fcup-locked&amp;lang=zh-TW", main["gate"],
                      "from the main site, back to the game's Portal page")
        self.assertNotIn("quickplay", main["button"])

    def test_the_way_back_after_signing_in_is_one_the_sign_in_page_accepts(self):
        """The sign-in page takes only plain ASCII return addresses: the link keeps the page and its plain
        settings, and leaves out lang and values in other scripts, so the teacher still comes back."""
        searches = ["?from=home", "?q=%E6%B0%B4%E6%9E%9C&lang=en", "?games=cup-locked,open-game&title=Fruit+words&lang=zh-TW",
                    "?games=cup-locked&title=%E6%B0%B4%E6%9E%9C%E5%96%AE%E5%AD%97", "?q=unit%203%2F4"]
        body = "const out=[];for(const search of " + json.dumps(searches) + "){location.pathname='/lessons/play';location.search=search;" \
               "out.push(decodeURIComponent(/login\\?next=([^&]*)/.exec(signInHref(locked))[1]));}console.log(JSON.stringify(out));"
        nexts = self.run_page(body)
        self.assertEqual(nexts, ["/lessons/play?from=home", "/lessons/play",
                                 "/lessons/play?games=cup-locked%2Copen-game&title=Fruit+words",
                                 "/lessons/play?games=cup-locked", "/lessons/play"])
        # Through the real sign-in page, in a throwaway app whose environment and modules are put back.
        previous = {name: module for name, module in sys.modules.items() if name == "app" or name.startswith("app.")}
        with mock.patch.dict(os.environ, {}), tempfile.TemporaryDirectory(prefix="cbg-next-") as storage:
            _fresh_env(storage)
            try:
                from app import create_app
                from app.db import execute, get_db
                from app.services.auth_service import persist_login_session
                from app.services.security import hash_password, iso
                from urllib.parse import quote

                app = create_app()
                with get_db() as db:
                    execute(db, """INSERT INTO users(username,email,password_hash,display_name,role,status,
                        email_verified_at,auth_version,created_at,updated_at)
                        VALUES ('nextteacher','next@example.test',?,'Next','teacher','active',?,1,?,?)""",
                            (hash_password("SecurePass!23"), iso(), iso(), iso()))
                    uid = db.execute("SELECT id FROM users WHERE username='nextteacher'").fetchone()[0]
                client = app.test_client()
                with client.session_transaction() as session:
                    persist_login_session(session, uid, auth_version=1)
                for wanted in nexts:
                    response = client.get("/login?next=" + quote(wanted, safe=""))
                    self.assertEqual(response.headers["Location"], wanted, wanted)
                    response.close()
            finally:
                for name in list(sys.modules):
                    if name == "app" or name.startswith("app."):
                        del sys.modules[name]
                sys.modules.update(previous)

    def test_every_play_path_shows_the_card_on_a_sign_in_answer(self):
        quick = _top_level("quickPlay")
        self.assertIn("if(!locked)sheet.fullscreenRequest=sheet.requestFullscreen", quick, "the card never opens full screen")
        gate = _top_level("showQuickGate")
        self.assertIn("Promise.resolve(sheet.fullscreenRequest).then(leave", gate, "full screen still on its way is left too")
        self.assertLess(quick.index("if(lockedForVisitor(game)){showQuickGate(sheet,game);return;}"), quick.index("/play?lang="))
        self.assertIn("if(response.status===401){showQuickGate(sheet,game);return;}", quick)
        start = _top_level("startGame")
        self.assertLess(start.index("if(lockedForVisitor(game))"), start.index("const response=await fetch("))
        self.assertIn("if(response.status===401)", start)
        lessons = (REVIVAL / "lessons.js").read_text(encoding="utf-8")
        self.assertIn("${lockedForVisitor(game) || game.signInNeeded ? playGate(game, 'compact') : game.external ?", lessons,
                      "the card comes first, even for a game that later opened elsewhere")
        self.assertIn("game.signInNeeded = true;\n          activeStage.innerHTML = stage();", lessons)
        self.assertIn("games.some(game => game.members_only)", lessons)
        cup = (REVIVAL / "carousel.js").read_text(encoding="utf-8")
        self.assertIn("if (response.status === 401) {", cup)
        self.assertIn("playGate(item || {slug}, 'frame')", cup)
        page = _top_level("gamePage")
        self.assertIn("${lockedForVisitor(g)?playGate(g,'cover'):", page)
        self.assertIn("if(response.status===401){if(currentGame===game)showPageGate(game);return;}", start)
        shown = _top_level("showPageGate")
        self.assertIn("$('.player-access')?.remove();", shown)
        self.assertIn("$('.play-gate .btn-primary',screen)?.focus();", shown)
        self.assertIn("T('Sign in to download')", page)
        css = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".play-gate{container-type:inline-size;width:min(640px,100%)", css,
                      "an inline-size container needs its own width")
        self.assertIn("align-content:safe center", css, "a card taller than its box scrolls from its top")
        self.assertIn(".lesson-stage-card:has(.play-gate){width:min(620px,100%)}", css)
        self.assertIn(".lesson-stage:not(.is-playing){overflow:auto}", css, "a lesson step scrolls instead of clipping")
        play = (ROOT / "app/templates/public/play.html").read_text(encoding="utf-8")
        self.assertIn('class="panel sign-in-to-play"', play, "the classic card keeps the page's own colours")
        self.assertNotIn("play-gate", play)

    def test_the_new_phrases_are_in_all_ten_languages(self):
        catalogs = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (REVIVAL / "locales").glob("*.json")}
        self.assertEqual(len(catalogs), 10)
        server = {path.stem: json.loads(path.read_text(encoding="utf-8"))["messages"]
                  for path in (ROOT / "app/static/i18n").glob("*.json")}
        for phrase in ("Sign in to play", "This game is free for teachers with a Teachers.games account.",
                       "Sign in to download", "Free for teachers",
                       "Playlist link copied. Games marked “Free for teachers” need a free teacher account; the others play "
                       "without signing in.",
                       "Do not disable school filtering or browser security. The hosted player is sandboxed. Most games "
                       "need no teacher login; games marked “Free for teachers” need a signed-in teacher."):
            values = {loc: catalog[phrase] for loc, catalog in catalogs.items()}
            self.assertEqual(len(set(values.values())), 10, phrase)
        for key in ("play.signInTitle", "play.signInBody", "game.signInToDownload", "admin.carouselOnlyGames",
                    "edit.carouselHostedOnly"):
            self.assertEqual(len({messages[key]["value"] for messages in server.values()}), 10, key)
        self.assertEqual(server["zh-TW"]["play.signInTitle"]["value"], catalogs["zh-TW"]["Sign in to play"])
        self.assertNotIn("Check each game’s requirements before teaching. A teacher account is not needed to browse and "
                         "play public games.", catalogs["en"], "the FAQ no longer says no account is ever needed")
        for loc, catalog in catalogs.items():
            badge = catalog["Free for teachers"]
            for key in [key for key in catalog if "“Free for teachers”" in key]:
                self.assertIn(badge, catalog[key], (loc, key, "every sentence quotes the badge as it is shown"))


if __name__ == "__main__":
    unittest.main()
