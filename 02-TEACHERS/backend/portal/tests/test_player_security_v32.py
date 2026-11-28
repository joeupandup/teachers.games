"""v3.2 regressions for the untrusted HTML player security boundary."""
import html as html_module
import os
import re
import secrets
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _fresh_env(storage):
    os.environ.update({
        "STORAGE_ROOT": storage,
        "DATABASE_PATH": str(Path(storage) / "player-security.sqlite3"),
        "SECRET_KEY": "player-security-unit-test-key-32chars!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "PLAYER_FRAME_ANCESTORS": "",
        "CBG_DEV": "1",
        "SESSION_COOKIE_SECURE": "0",
        "MAIL_ENABLED": "0",
        "ADMIN_BOOTSTRAP_USERNAME": "",
        "ADMIN_BOOTSTRAP_EMAIL": "",
        "ADMIN_BOOTSTRAP_PASSWORD": "",
        "CBG_SKIP_DOTENV": "1",
    })
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]


class PlayerSecurityV32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        cls._create_game("secure-published", "published", "secure_owner")
        cls._create_game("secure-draft", "draft", "draft_owner")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _create_game(cls, slug, status, username):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        public_id = secrets.token_hex(10)
        game_dir = cls.storage / "games" / public_id / "v1"
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "index.html").write_text(
            "<!doctype html><html><head><script src='game.js'></script></head>"
            "<body><a href='extra.html'>Next</a></body></html>",
            encoding="utf-8",
        )
        (game_dir / "extra.html").write_text(
            "<html><script>top.location='/should-never-escape'</script><body>two</body></html>",
            encoding="utf-8",
        )
        (game_dir / "active.svg").write_text(
            "<svg xmlns='http://www.w3.org/2000/svg' onload='top.location=\"/escape\"'>"
            "<text>unsafe if unsandboxed</text></svg>",
            encoding="utf-8",
        )
        (game_dir / "game.js").write_text("window.gameLoaded=true", encoding="utf-8")
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                (
                    username,
                    f"{username}@example.test",
                    hash_password("SecurePass!23"),
                    username,
                    now,
                    now,
                    now,
                ),
            )
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            licence = fetchone(db, "SELECT id FROM licences WHERE is_default = 1 LIMIT 1")
            execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,
                   licence_id,ingest_path,ownership_attested,current_version,published_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?, 'static_zip',1,1,?,?,?)""",
                (
                    public_id,
                    slug,
                    owner["id"],
                    slug,
                    "security test",
                    "security test",
                    status,
                    licence["id"],
                    now if status == "published" else None,
                    now,
                    now,
                ),
            )
            game = fetchone(db, "SELECT id FROM games WHERE slug = ?", (slug,))
            execute(
                db,
                """INSERT INTO game_versions(game_id,version_number,changelog,html_path,
                   playable_entry,file_count,byte_size,validation_json,created_at,created_by)
                   VALUES (?,1,'initial',?,'index.html',4,500,'{}',?,?)""",
                (
                    game["id"],
                    (
                        (game_dir / "index.html").relative_to(cls.storage).as_posix()
                        if status == "published"
                        else str(game_dir / "index.html")
                    ),
                    now,
                    owner["id"],
                ),
            )

    def setUp(self):
        self.app.config["PLAYER_BASE_URL"] = ""
        self.app.config["PLAYER_FRAME_ANCESTORS"] = ""

    def _login_session(self, username, *, permanent=False):
        from app.db import fetchone, get_db

        client = self.app.test_client()
        with get_db() as db:
            user = fetchone(db, "SELECT id, auth_version FROM users WHERE username = ?", (username,))
        from app.services.auth_service import persist_login_session

        with client.session_transaction() as session:
            persist_login_session(session, user["id"], auth_version=user["auth_version"])
            session.permanent = permanent
        return client

    def test_every_game_page_rule_pairs_the_forms_box_with_form_action_none(self):
        """D101: every kind of game page gets the same box, and always with form-action 'none': published or draft,
        a ZIP package or a pasted game. The draft, lesson and members-only frames are checked by request too
        (test_security_gauntlet_w2c_player, test_lesson_preview, test_members_only)."""
        from app.routes.api_play import _game_document_csp
        with self.app.app_context():
            for remote in (True, False):
                for package in ("", "https://classboardgames.com/upload/game-asset/secure-published/_v/1/"):
                    for local_blobs in (False, True):
                        with self.subTest(remote=remote, package=package, local_blobs=local_blobs):
                            csp = _game_document_csp(allow_remote_https=remote, package=package,
                                                     local_blobs=local_blobs)
                            rules = dict(part.strip().partition(" ")[::2] for part in csp.split(";") if part.strip())
                            self.assertEqual(csp.split(";", 1)[0], "sandbox allow-scripts allow-pointer-lock allow-forms")
                            self.assertEqual(rules["form-action"], "'none'")

    def test_direct_frame_is_csp_sandboxed_and_cookie_less(self):
        client = self._login_session("draft_owner", permanent=True)
        response = client.get("/play-frame/secure-published")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        csp = response.headers.get("Content-Security-Policy", "")
        # D101: exactly this box; Submit buttons only ever come with form-action 'none' (asserted below).
        self.assertEqual(csp.split(";", 1)[0], "sandbox allow-scripts allow-pointer-lock allow-forms")
        self.assertNotIn("allow-same-origin", csp)
        self.assertIn("script-src 'unsafe-inline' 'self' https:", csp)
        self.assertIn("style-src 'unsafe-inline' 'self' https:", csp)
        self.assertIn("img-src 'self' data: blob: https:", csp)
        self.assertIn("media-src 'self' data: blob: https:", csp)
        self.assertIn("font-src 'self' data: https:", csp)
        self.assertIn("default-src 'none'", csp)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("form-action 'none'", csp)
        self.assertIn("frame-src 'none'", csp)
        self.assertIn("child-src 'none'", csp)
        self.assertNotIn("child-src *", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("frame-ancestors 'self';", csp)
        for forbidden_token in (
            "allow-same-origin", "allow-top-navigation",
            "allow-popups", "allow-downloads",
        ):
            self.assertNotIn(forbidden_token, csp)
        self.assertEqual(response.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(response.headers.get("Cross-Origin-Resource-Policy"), "cross-origin")
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertNotIn("X-Frame-Options", response.headers)
        self.assertNotIn("Set-Cookie", response.headers)

        # Method mismatches and automatic OPTIONS handling are active-content
        # paths too: they must not fall back to a Portal template/session.
        for method in ("post", "options"):
            with self.subTest(method=method):
                blocked = getattr(client, method)(
                    "/play-frame/secure-published"
                )
                self.assertGreaterEqual(blocked.status_code, 400)
                self.assertEqual(
                    blocked.get_data(as_text=True), "Player resource unavailable."
                )
                self.assertIn(
                    "default-src 'none'",
                    blocked.headers.get("Content-Security-Policy", ""),
                )
                self.assertEqual(blocked.headers.get("Cache-Control"), "no-store")
                self.assertNotIn("Set-Cookie", blocked.headers)

        # Exact roots and malformed descendants must be isolated before an app
        # error template or context processor can create Portal session state.
        for path in (
            "/play-frame",
            "/game-asset",
            "/play-frame/secure-published/extra",
            "/game-asset/secure-published",
        ):
            for method in ("get", "post", "options"):
                with self.subTest(path=path, method=method):
                    blocked = getattr(client, method)(path)
                    self.addCleanup(blocked.close)
                    self.assertGreaterEqual(blocked.status_code, 400)
                    self.assertEqual(
                        blocked.get_data(as_text=True),
                        "Player resource unavailable.",
                    )
                    self.assertNotIn("<html", blocked.get_data(as_text=True).lower())
                    blocked_csp = blocked.headers.get("Content-Security-Policy", "")
                    self.assertIn("sandbox", blocked_csp)
                    self.assertIn("default-src 'none'", blocked_csp)
                    self.assertEqual(blocked.headers.get("Cache-Control"), "no-store")
                    self.assertNotIn("Set-Cookie", blocked.headers)
        self.assertEqual(client.get("/dashboard").status_code, 200)

    def test_direct_html_and_svg_assets_are_never_unsandboxed(self):
        client = self.app.test_client()
        html_response = client.get("/game-asset/secure-published/extra.html")
        self.addCleanup(html_response.close)
        self.assertEqual(html_response.status_code, 415)
        self.assertTrue(html_response.content_type.startswith("text/plain"))
        html_csp = html_response.headers.get("Content-Security-Policy", "")
        self.assertIn("sandbox", html_csp)
        self.assertIn("default-src 'none'", html_csp)
        self.assertNotIn("allow-same-origin", html_csp)
        self.assertNotIn("X-Frame-Options", html_response.headers)
        self.assertNotIn("Set-Cookie", html_response.headers)
        self.assertEqual(
            html_response.headers.get("Cross-Origin-Resource-Policy"), "cross-origin"
        )
        self.assertEqual(html_response.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(html_response.headers.get("Cache-Control"), "no-store")

        svg_response = client.get("/game-asset/secure-published/active.svg")
        self.addCleanup(svg_response.close)
        self.assertEqual(svg_response.status_code, 200)
        self.assertIn("image/svg+xml", svg_response.content_type)
        svg_csp = svg_response.headers.get("Content-Security-Policy", "")
        self.assertIn("sandbox", svg_csp)
        self.assertIn("script-src 'none'", svg_csp)
        self.assertNotIn("allow-same-origin", svg_csp)
        self.assertEqual(
            svg_response.headers.get("Cross-Origin-Resource-Policy"), "cross-origin"
        )
        self.assertEqual(svg_response.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(svg_response.headers.get("Cache-Control"), "no-store")

        owner = self._login_session("draft_owner", permanent=True)
        self.assertEqual(owner.get("/dashboard").status_code, 200)
        missing = owner.get("/game-asset/secure-published/missing.js")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.get_data(as_text=True), "Player resource unavailable.")
        self.assertIn("default-src 'none'", missing.headers.get("Content-Security-Policy", ""))
        self.assertNotIn("Set-Cookie", missing.headers)
        self.assertEqual(owner.get("/dashboard").status_code, 200)

    def test_iframe_never_grants_same_origin(self):
        response = self.app.test_client().get("/games/secure-published/play")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        iframe = re.search(r"<iframe\b.*?</iframe>", page, flags=re.S)
        self.assertIsNotNone(iframe)
        self.assertIn('sandbox="allow-scripts allow-pointer-lock allow-forms"', iframe.group(0))  # D101
        self.assertNotIn("allow-same-origin", iframe.group(0))
        self.assertNotIn('allow="fullscreen"', iframe.group(0))
        self.assertIn('referrerpolicy="no-referrer"', iframe.group(0))
        self.assertEqual(response.headers.get("Cache-Control"), "private, no-store")

    def test_separate_player_base_and_mounted_upload_path(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com/upload"
        response = self.app.test_client().get(
            "/games/secure-published/play",
            base_url="https://classboardgames.com",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        )
        page = response.get_data(as_text=True)
        self.assertIn(
            'src="https://play.classboardgames.com/upload/play-frame/secure-published"',
            page,
        )
        self.assertNotIn("/upload/upload/", page)
        portal_csp = response.headers.get("Content-Security-Policy", "")
        self.assertIn("frame-src 'self' https://play.classboardgames.com", portal_csp)

        from app.services.player_security import frame_ancestor_sources, player_base_url
        with self.app.app_context():
            for malformed in (
                "https://play.example/%2e%2e/admin",
                "https://play.example/%2fadmin",
                "https://play.example\\evil",
                "https://*.example",
            ):
                with self.subTest(malformed=malformed):
                    self.app.config["PLAYER_BASE_URL"] = malformed
                    with self.assertRaises(RuntimeError):
                        player_base_url()
            for same_origin in (
                "https://classboardgames.com",
                "https://classboardgames.com:443/player",
            ):
                with self.subTest(same_origin=same_origin):
                    self.app.config["PLAYER_BASE_URL"] = same_origin
                    with self.assertRaises(RuntimeError):
                        player_base_url()
            self.app.config["PLAYER_BASE_URL"] = ""
            self.app.config["PLAYER_FRAME_ANCESTORS"] = (
                "https://portal-staging.classboardgames.com,"
                "https://ignored.example/path,https://*.wild.example"
            )
            ancestors = frame_ancestor_sources()
        self.assertIn("https://portal-staging.classboardgames.com", ancestors)
        self.assertNotIn("https://ignored.example", ancestors)
        self.assertFalse(any("wild.example" in item for item in ancestors))

    def test_root_player_base_strips_the_portal_upload_mount(self):
        """Canonical Worker layout: public player at /, Flask origin at /upload."""
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        response = self.app.test_client().get(
            "/games/secure-published/play",
            base_url="https://classboardgames.com",
            environ_overrides={"SCRIPT_NAME": "/upload"},
        )
        page = response.get_data(as_text=True)
        self.assertIn(
            'src="https://play.classboardgames.com/play-frame/secure-published"',
            page,
        )
        self.assertNotIn("play.classboardgames.com/upload/play-frame", page)
        self.assertIn(
            "frame-src 'self' https://play.classboardgames.com",
            response.headers.get("Content-Security-Policy", ""),
        )

    def test_draft_preview_uses_authenticated_exchange_and_bound_cookie(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com/upload"
        owner = self._login_session("draft_owner", permanent=True)
        play_page = owner.get("/games/secure-draft/play")
        self.assertEqual(play_page.status_code, 200)
        match = re.search(r'<iframe[^>]+src="([^"]+)"', play_page.get_data(as_text=True), re.S)
        self.assertIsNotNone(match)
        bootstrap_url = html_module.unescape(match.group(1))
        parsed = urlsplit(bootstrap_url)
        self.assertEqual(parsed.netloc, "")
        self.assertIn("/player-preview/secure-draft/", parsed.path)
        bootstrap = owner.get(parsed.path, follow_redirects=False)
        self.assertEqual(bootstrap.status_code, 302)
        self.assertIn("cbg_player_preview_v1=", bootstrap.headers.get("Set-Cookie", ""))
        self.assertIn("HttpOnly", bootstrap.headers.get("Set-Cookie", ""))
        self.assertIn("SameSite=Strict", bootstrap.headers.get("Set-Cookie", ""))
        self.assertIn("Path=/", bootstrap.headers.get("Set-Cookie", ""))
        self.assertNotIn("Domain=", bootstrap.headers.get("Set-Cookie", ""))
        preview_path = urlsplit(bootstrap.headers["Location"]).path
        self.assertIn("/_preview_session/", preview_path)
        self.assertNotIn(parsed.path.rsplit("/", 1)[-1], preview_path)

        # A real permanent Portal login must not be opened or refreshed by the
        # active frame, and the browser's Portal login remains usable afterward.
        frame_with_portal_login = owner.get(preview_path)
        self.addCleanup(frame_with_portal_login.close)
        self.assertEqual(frame_with_portal_login.status_code, 200)
        self.assertNotIn("Set-Cookie", frame_with_portal_login.headers)
        self.assertEqual(owner.get("/dashboard").status_code, 200)

        # The active request does not need or consume the Portal session.
        owner.delete_cookie(self.app.config["SESSION_COOKIE_NAME"], domain="localhost")
        frame = owner.get(preview_path)
        self.assertEqual(frame.status_code, 200)
        preview_csp = frame.headers.get("Content-Security-Policy", "")
        self.assertIn("script-src 'unsafe-inline' 'self' 'unsafe-eval'", preview_csp)
        self.assertIn("img-src 'self' data: blob:", preview_csp)
        self.assertNotIn("https:", preview_csp.split("frame-ancestors", 1)[0])
        permissions = frame.headers.get("Permissions-Policy", "")
        self.assertIn("clipboard-read=()", permissions)
        self.assertIn("clipboard-write=()", permissions)
        frame_html = frame.get_data(as_text=True)
        asset_match = re.search(r'<base href="([^"]+)"', frame_html)
        self.assertIsNotNone(asset_match)
        asset_base = asset_match.group(1)
        self.assertIn("/game-asset/secure-draft/_preview_session/", asset_base)
        asset_internal = urlsplit(asset_base).path + "game.js"
        asset = owner.get(asset_internal)
        self.addCleanup(asset.close)
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"gameLoaded", asset.data)
        self.assertEqual(asset.headers.get("Cache-Control"), "no-store")
        self.assertEqual(asset.headers.get("Cross-Origin-Resource-Policy"), "cross-origin")
        self.assertEqual(asset.headers.get("Access-Control-Allow-Origin"), "*")

        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/play-frame/secure-draft").status_code, 404)
        self.assertEqual(anonymous.get(preview_path).status_code, 404)
        # Opaque-origin ES modules/fonts omit same-origin credentials. The
        # signed, short-lived handle therefore authorizes bound assets without
        # either the Portal cookie or the HttpOnly preview cookie.
        capability_asset = anonymous.get(asset_internal)
        self.addCleanup(capability_asset.close)
        self.assertEqual(capability_asset.status_code, 200)
        other_user = self._login_session("secure_owner")
        self.assertEqual(other_user.get(parsed.path).status_code, 404)
        handle_start = preview_path.index("/_preview_session/") + len("/_preview_session/")
        tamper_at = handle_start + (len(preview_path) - handle_start) // 2
        replacement = "A" if preview_path[tamper_at] != "A" else "B"
        tampered = preview_path[:tamper_at] + replacement + preview_path[tamper_at + 1:]
        self.assertEqual(owner.get(tampered).status_code, 404)
        asset_handle_start = asset_internal.index("/_preview_session/") + len(
            "/_preview_session/"
        )
        asset_handle_end = asset_internal.rfind("/game.js")
        asset_handle = asset_internal[asset_handle_start:asset_handle_end]
        asset_tamper_at = len(asset_handle) // 2
        asset_replacement = "A" if asset_handle[asset_tamper_at] != "A" else "B"
        tampered_asset_handle = (
            asset_handle[:asset_tamper_at]
            + asset_replacement
            + asset_handle[asset_tamper_at + 1:]
        )
        tampered_asset = (
            asset_internal[:asset_handle_start]
            + tampered_asset_handle
            + asset_internal[asset_handle_end:]
        )
        self.assertEqual(anonymous.get(tampered_asset).status_code, 404)

        # A preview session is bound to the current owner and draft status.
        from app.db import execute, fetchone, get_db
        with get_db() as db:
            original = fetchone(
                db, "SELECT owner_id, status FROM games WHERE slug = ?", ("secure-draft",)
            )
            replacement_owner = fetchone(
                db, "SELECT id FROM users WHERE username = ?", ("secure_owner",)
            )
        try:
            with get_db() as db:
                execute(
                    db,
                    "UPDATE games SET owner_id = ?, status = 'published' WHERE slug = ?",
                    (replacement_owner["id"], "secure-draft"),
                )
            self.assertEqual(owner.get(preview_path).status_code, 404)
            self.assertEqual(anonymous.get(asset_internal).status_code, 404)
        finally:
            with get_db() as db:
                execute(
                    db,
                    "UPDATE games SET owner_id = ?, status = ? WHERE slug = ?",
                    (original["owner_id"], original["status"], "secure-draft"),
                )
        arbitrary = "A" * 40
        self.assertEqual(
            anonymous.get(
                f"/play-frame/secure-published/_preview_session/{arbitrary}"
            ).status_code,
            404,
        )
        self.assertEqual(
            anonymous.get(
                f"/game-asset/secure-published/_preview_session/{arbitrary}/game.js"
            ).status_code,
            404,
        )

    def test_preview_token_is_bound_to_current_version(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        owner = self._login_session("draft_owner")
        page = owner.get("/games/secure-draft/play").get_data(as_text=True)
        bootstrap_url = html_module.unescape(
            re.search(r'<iframe[^>]+src="([^"]+)"', page, re.S).group(1)
        )
        path = urlsplit(bootstrap_url).path

        from app.db import execute, get_db
        try:
            with get_db() as db:
                execute(db, "UPDATE games SET current_version = 2 WHERE slug = ?", ("secure-draft",))
            self.assertEqual(owner.get(path).status_code, 404)
        finally:
            with get_db() as db:
                execute(db, "UPDATE games SET current_version = 1 WHERE slug = ?", ("secure-draft",))

    def test_draft_preview_capability_expires(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        self.app.config["PLAYER_PREVIEW_TOKEN_TTL"] = "60"
        owner = self._login_session("draft_owner")
        issued_at = int(time.time())
        try:
            with mock.patch("itsdangerous.timed.time.time", return_value=issued_at):
                page = owner.get("/games/secure-draft/play").get_data(as_text=True)
                url = html_module.unescape(
                    re.search(r'<iframe[^>]+src="([^"]+)"', page, re.S).group(1)
                )
                exchange = owner.get(urlsplit(url).path, follow_redirects=False)
                preview_path = urlsplit(exchange.headers["Location"]).path
                frame = owner.get(preview_path).get_data(as_text=True)
                asset_base = re.search(r'<base href="([^"]+)"', frame).group(1)
                asset_path = urlsplit(asset_base).path + "game.js"
            with mock.patch("itsdangerous.timed.time.time", return_value=issued_at + 61):
                expired = owner.get(urlsplit(url).path)
                expired_frame = owner.get(preview_path)
                expired_asset = self.app.test_client().get(asset_path)
            self.assertEqual(expired.status_code, 404)
            self.assertEqual(expired_frame.status_code, 404)
            self.assertEqual(expired_asset.status_code, 404)
        finally:
            self.app.config.pop("PLAYER_PREVIEW_TOKEN_TTL", None)


if __name__ == "__main__":
    unittest.main()
