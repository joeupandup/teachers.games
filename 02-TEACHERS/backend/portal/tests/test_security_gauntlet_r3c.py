"""Wave-2 LOOP-2 Round 3 Lane C: leftover player 308 / BASE_PATH / preview / CSP.

IDs CBG-SEC-138 – CBG-SEC-142. Round-1 018–022 and round-2 078–082 are not
re-reported. Playwright is blocked; effects are proven with the Flask test
client and a Node execution of the deployable Worker.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_WORKER = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare/player-worker.js"

sys.path.insert(0, str(ROOT))

from tests.test_security_gauntlet_w2i_worker import (  # noqa: E402
    REVIEWED_PLAYER_WORKER_SHA256,
)

SANDBOX_FORBIDDEN = (
    "allow-same-origin",
    "allow-forms",
    "allow-popups",
    "allow-top-navigation",
)
WORKER_FAIL_CLOSED_CSP = (
    "sandbox; default-src 'none'; child-src 'none'; frame-ancestors 'none'; "
    "base-uri 'none'; object-src 'none'"
)


def parse_csp(header: str) -> dict[str, str]:
    parsed = {}
    for part in (header or "").split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, rest = part.partition(" ")
        parsed[name.lower()] = rest.strip()
    return parsed


def _fresh_env(storage: str, **extra) -> None:
    env = {
        "STORAGE_ROOT": storage,
        "DATABASE_PATH": str(Path(storage) / "r3c-player.sqlite3"),
        "SECRET_KEY": "r3c-player-security-test-key-32chars!!",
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
    }
    env.update(extra)
    os.environ.update(env)
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]


def _create_game(storage: Path, slug, status, username, html, extra_files=None):
    from app.db import execute, fetchone, get_db
    from app.services.security import hash_password, iso

    now = iso()
    public_id = secrets.token_hex(10)
    game_dir = storage / "games" / public_id / "v1"
    game_dir.mkdir(parents=True, exist_ok=True)
    (game_dir / "index.html").write_text(html, encoding="utf-8")
    (game_dir / "game.js").write_text("window.gameLoaded=true", encoding="utf-8")
    if extra_files:
        for rel, content in extra_files.items():
            path = game_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    with get_db() as db:
        existing = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
        if existing:
            owner = existing
        else:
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
                "r3c",
                "r3c",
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
               VALUES (?,1,'initial',?,'index.html',2,120,'{}',?,?)""",
            (
                game["id"],
                (game_dir / "index.html").relative_to(storage).as_posix(),
                now,
                owner["id"],
            ),
        )
    return game_dir


class _R3CAssertMixin:
    def _login(self, username):
        from app.db import fetchone, get_db
        from app.services.auth_service import persist_login_session

        client = self.app.test_client()
        with get_db() as db:
            user = fetchone(
                db, "SELECT id, auth_version FROM users WHERE username = ?", (username,)
            )
        with client.session_transaction() as session:
            persist_login_session(session, user["id"], auth_version=user["auth_version"])
            session.permanent = True
        return client

    def _assert_no_session_cookie(self, response):
        self.assertNotIn("Set-Cookie", response.headers)
        cookies = response.headers.getlist("Set-Cookie")
        self.assertFalse(cookies)
        joined = " ".join(cookies).lower()
        self.assertNotIn("cbg_portal_session", joined)
        self.assertNotIn("sid=", joined)
        self.assertNotIn("uid=", joined)

    def _assert_player_error(self, response, *, status=None):
        if status is not None:
            self.assertEqual(response.status_code, status)
        else:
            self.assertGreaterEqual(response.status_code, 400)
        self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
        self.assertEqual(response.get_data(), b"Player resource unavailable.")
        self.assertIn("text/plain", response.content_type)
        self._assert_no_session_cookie(response)
        self.assertFalse(response.headers.get("Location"))
        self.assertNotIn(b"Redirecting", response.data)
        self.assertNotIn(b"TOPSECRET", response.data)
        self.assertNotIn(b"DRAFTSECRET", response.data)
        self.assertNotIn(b"portal.js", response.data)
        header = response.headers.get("Content-Security-Policy", "")
        self.assertEqual(header, WORKER_FAIL_CLOSED_CSP)
        parsed = parse_csp(header)
        self.assertEqual(parsed.get("default-src"), "'none'")
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-ancestors"), "'none'")
        self.assertEqual(parsed.get("base-uri"), "'none'")
        self.assertEqual(parsed.get("object-src"), "'none'")
        self.assertIn("sandbox", parsed)
        for token in SANDBOX_FORBIDDEN:
            self.assertNotIn(token, header)

    def _assert_player_document(self, response):
        self.assertEqual(response.status_code, 200)
        header = response.headers.get("Content-Security-Policy", "")
        parsed = parse_csp(header)
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("connect-src"), "'none'")
        self.assertNotIn("allow-same-origin", header)
        self._assert_no_session_cookie(response)
        self.assertFalse(response.headers.get("Location"))


class _R3CAppMixin(_R3CAssertMixin):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        (cls.storage / "SECRET_SHOULD_NOT_LEAK.txt").write_text("TOPSECRET", encoding="utf-8")
        _create_game(
            cls.storage,
            "r3c-pub",
            "published",
            "r3c_pub_owner",
            "<!doctype html><html><head></head><body>LIVE</body></html>",
            extra_files={
                "foo/_preview_session/tok/game.js": "NESTED_PREVIEW_ASSET",
                "_PREVIEW_SESSION/tok/game.js": "MIXED_PREVIEW_ASSET",
                "_preview_session.js": "PREVIEW_JS_FILENAME",
                "_preview_session_backup/game.js": "PREVIEW_BACKUP",
            },
        )
        _create_game(
            cls.storage,
            "r3c-draft",
            "draft",
            "r3c_draft_owner",
            "<!doctype html><html><head></head><body>DRAFTSECRET</body></html>",
            extra_files={"foo/_preview_session/tok/game.js": "DRAFT_NESTED"},
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


class _R3CPrefixedAppMixin(_R3CAssertMixin):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name, BASE_PATH="/upload")
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        _create_game(
            cls.storage,
            "r3c-pub",
            "published",
            "r3c_pub_owner",
            "<!doctype html><html><head></head><body>LIVE</body></html>",
            extra_files={"foo/_preview_session/tok/game.js": "NESTED_PREVIEW_ASSET"},
        )
        _create_game(
            cls.storage,
            "r3c-draft",
            "draft",
            "r3c_draft_owner",
            "<!doctype html><html><head></head><body>DRAFTSECRET</body></html>",
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


def _run_worker(paths):
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("Node.js is required for Worker execution tests")
    encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
    harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
const worker = mod.default;
const calls = [];
globalThis.fetch = async (url) => {{
  calls.push(String(url));
  return new Response("<html>game</html>", {{
    status: 200,
    headers: {{ "content-type": "text/html", "set-cookie": "portal=1" }},
  }});
}};
const env = {{
  ORIGIN_BASE_URL: "https://classboardgames.com/upload",
  PLAYER_MOUNT_PATH: "/",
  PORTAL_ORIGINS: "https://classboardgames.com",
}};
const paths = {json.dumps(list(paths))};
const out = [];
for (const p of paths) {{
  const before = calls.length;
  const r = await worker.fetch(new Request("https://play.classboardgames.com" + p), env);
  out.push({{
    path: p,
    status: r.status,
    fetches: calls.length - before,
    loc: r.headers.get("location") || "",
    cookie: r.headers.get("set-cookie") || "",
    csp: r.headers.get("content-security-policy") || "",
    body: (await r.text()).slice(0, 160),
  }});
}}
console.log(JSON.stringify(out));
"""
    completed = subprocess.run(
        [node, "--input-type=module", "-"],
        input=harness,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


class Wave2C138MergeSlashLeftoverTests(_R3CPrefixedAppMixin, unittest.TestCase):
    """CBG-SEC-138: merge_slashes 308 leftover after BASE_PATH (`///`, encoded slashes)."""

    def test_base_path_extra_slashes_are_not_unsandboxed_308_html(self):
        client = self.app.test_client()
        logged = self._login("r3c_pub_owner")
        paths = (
            "/upload//play-frame/r3c-pub",
            "/upload///play-frame/r3c-pub",
            "/upload////play-frame/r3c-pub",
            "/upload/%2f/play-frame/r3c-pub",
            "/upload/%2F/play-frame/r3c-pub",
            "/upload/play-frame///r3c-pub",
            "/upload/play-frame/%2f/r3c-pub",
            "/upload/game-asset//r3c-pub/game.js",
            "/upload/game-asset/r3c-pub///game.js",
            "/upload//play-frame/javascript:alert(1)",
            "/upload//play-frame/r3c-pub%0d%0aSet-Cookie:%20pwn=1",
        )
        for path in paths:
            with self.subTest(path=path):
                for who, actor in (("anon", client), ("logged", logged)):
                    response = actor.get(path)
                    self._assert_player_error(response)
                    response.close()

    def test_encoded_and_trailing_slash_assets_do_not_skip_empty_segments(self):
        logged = self._login("r3c_pub_owner")
        paths = (
            "/upload/game-asset/r3c-pub/game.js/",
            "/upload/game-asset/r3c-pub/game.js//",
            "/upload/game-asset/r3c-pub/%252f/game.js",
            "/upload/game-asset/r3c-pub/%2f/game.js",
            "/upload/game-asset/r3c-pub/%2fgame.js",
            "/game-asset/r3c-pub/game.js/",
        )
        for path in paths:
            with self.subTest(path=path):
                response = logged.get(path)
                self.assertNotEqual(response.status_code, 200, path)
                self.assertNotIn(b"gameLoaded", response.data)
                if path.startswith("/upload/game-asset") or path.startswith("/game-asset"):
                    if response.status_code >= 400:
                        self._assert_player_error(response)
                response.close()

    def test_head_and_post_leftover_slashes_are_fail_closed(self):
        logged = self._login("r3c_pub_owner")
        path = "/upload//play-frame/r3c-pub"
        headed = logged.head(path)
        self.addCleanup(headed.close)
        self.assertNotIn(headed.status_code, {301, 302, 303, 307, 308})
        self.assertFalse(headed.headers.get("Location"))
        self._assert_no_session_cookie(headed)
        parsed = parse_csp(headed.headers.get("Content-Security-Policy", ""))
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertNotIn("allow-same-origin", headed.headers.get("Content-Security-Policy", ""))

        posted = logged.post(path, data={"csrf_token": "x", "title": "x"})
        self.addCleanup(posted.close)
        self._assert_player_error(posted, status=405)

    def test_canonical_prefixed_player_paths_still_serve(self):
        frame = self.app.test_client().get("/upload/play-frame/r3c-pub")
        self.addCleanup(frame.close)
        self._assert_player_document(frame)
        self.assertIn(b"LIVE", frame.data)
        asset = self.app.test_client().get("/upload/game-asset/r3c-pub/game.js")
        self.addCleanup(asset.close)
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"gameLoaded", asset.data)
        self._assert_no_session_cookie(asset)

    def test_worker_rejects_empty_and_encoded_slash_segments(self):
        token = "a" * 40
        rows = _run_worker((
            "/play-frame///math-game",
            "/play-frame////math-game",
            "/game-asset/math-game///game.js",
            "/game-asset/math-game/%2f/game.js",
            "/game-asset/math-game/%252f/game.js",
            "/game-asset/math-game/game.js/",
            "/play-frame%2f%2fmath-game",
            f"/game-asset/draft/foo/_preview_session/{token}/game.js",
        ))
        for row in rows:
            with self.subTest(path=row["path"]):
                self.assertGreaterEqual(row["status"], 400)
                self.assertEqual(row["fetches"], 0)
                self.assertFalse(row["loc"])
                self.assertFalse(row["cookie"])
                self.assertNotIn("Redirecting", row["body"])
                self.assertIn("child-src 'none'", row["csp"])
                self.assertNotIn("allow-same-origin", row["csp"])


class Wave2C139BasePathClassifierTests(_R3CPrefixedAppMixin, unittest.TestCase):
    """CBG-SEC-139: BASE_PATH classifier leftover (089 class) including mixed-case mount."""

    def test_classifier_strips_casefold_mount_and_collapsed_slashes(self):
        from app.routes.api_play import player_session_blocked, player_surface_kind, portal_local_path

        self.assertEqual(portal_local_path("/upload//play-frame/x"), "/play-frame/x")
        self.assertEqual(portal_local_path("/UPLOAD/play-frame/x"), "/play-frame/x")
        self.assertEqual(portal_local_path("/Upload/play-frame/x"), "/play-frame/x")
        self.assertEqual(player_surface_kind("/upload//play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/upload///play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/UPLOAD/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/Upload/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/upload/%2f/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/%75pload/play-frame/x"), "frame")
        self.assertEqual(player_surface_kind("/upload/PLAY-FRAME/x"), "")
        self.assertEqual(player_surface_kind("/upload/x/play-frame/y"), "")
        self.assertTrue(player_session_blocked("/upload//play-frame/x"))
        self.assertTrue(player_session_blocked("/UPLOAD/play-frame/x"))
        self.assertTrue(player_session_blocked("/upload/PLAY-FRAME/x"))
        self.assertFalse(player_session_blocked("/upload/x/play-frame/y"))
        self.assertFalse(player_session_blocked("/upload/login"))

    def test_case_variant_mount_play_frame_is_player_error_without_cookie(self):
        logged = self._login("r3c_pub_owner")
        paths = (
            "/UPLOAD/play-frame/r3c-pub",
            "/Upload/play-frame/r3c-pub",
            "/uPlOaD/play-frame/r3c-pub",
            "/UPLOAD/play-frame/missing",
            "/UPLOAD/game-asset/r3c-pub/game.js",
        )
        for path in paths:
            with self.subTest(path=path):
                response = logged.get(path)
                self._assert_player_error(response, status=404)
                response.close()

    def test_mixed_case_play_frame_after_real_mount_stays_portal_without_cookie(self):
        logged = self._login("r3c_pub_owner")
        portal_paths = (
            "/upload/PLAY-FRAME/r3c-pub",
            "/upload/Play-Frame/r3c-pub",
            "/upload/GAME-ASSET/r3c-pub/game.js",
        )
        for path in portal_paths:
            with self.subTest(path=path):
                response = logged.get(path)
                self.addCleanup(response.close)
                self.assertEqual(response.status_code, 404)
                header = response.headers.get("Content-Security-Policy", "")
                self.assertIn("script-src 'self'", header)
                self.assertNotIn("sandbox allow-scripts allow-pointer-lock", header)
                self.assertNotIn("allow-same-origin", header)
                self.assertIn(b"portal.js", response.data)
                self._assert_no_session_cookie(response)

    def test_substring_and_home_remain_portal(self):
        logged = self._login("r3c_pub_owner")
        response = logged.get("/upload/x/play-frame/y")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 404)
        self.assertIn(b"portal.js", response.data)
        self.assertIn("script-src 'self'", response.headers.get("Content-Security-Policy", ""))
        self.assertNotEqual(response.get_data(), b"Player resource unavailable.")

        home = logged.get("/upload/")
        self.addCleanup(home.close)
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"portal.js", home.data)


class Wave2C140NestedPreviewAssetTests(_R3CAppMixin, unittest.TestCase):
    """CBG-SEC-140: nested `_preview_session` is not an origin asset (108 leftover)."""

    def test_leading_double_slash_play_frame_is_classified_and_cookieless(self):
        from app.routes.api_play import player_session_blocked, player_surface_kind

        self.assertEqual(player_surface_kind("//play-frame/r3c-pub"), "frame")
        self.assertTrue(player_session_blocked("//play-frame/r3c-pub"))
        logged = self._login("r3c_pub_owner")
        # test_client.get("//play-frame/...") is protocol-relative (host=play-frame).
        # PATH_INFO leftover `//play-frame/<slug>` is the real merge_slashes case.
        response = logged.open(
            "/play-frame/r3c-pub",
            method="GET",
            environ_overrides={"PATH_INFO": "//play-frame/r3c-pub"},
        )
        self.addCleanup(response.close)
        self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
        self._assert_no_session_cookie(response)
        self.assertFalse(response.headers.get("Location"))
        self.assertNotIn(b"Redirecting", response.data)
        self.assertNotIn("allow-same-origin", response.headers.get("Content-Security-Policy", ""))
        if response.status_code == 200:
            self._assert_player_document(response)
            self.assertIn(b"LIVE", response.data)
        else:
            self._assert_player_error(response)

    def test_nested_preview_components_are_404_on_published_and_draft(self):
        owner = self._login("r3c_pub_owner")
        draft_owner = self._login("r3c_draft_owner")
        anon = self.app.test_client()
        paths = (
            "/game-asset/r3c-pub/foo/_preview_session/tok/game.js",
            "/game-asset/r3c-pub/foo/_PREVIEW_SESSION/tok/game.js",
            "/game-asset/r3c-pub/foo/_Preview_Session/tok/game.js",
            "/game-asset/r3c-pub/foo/%5fpreview_session/tok/game.js",
            "/game-asset/r3c-pub/_PREVIEW_SESSION/tok/game.js",
            "/game-asset/r3c-draft/foo/_preview_session/tok/game.js",
            "/play-frame/r3c-draft/foo/_preview_session/tok",
        )
        for path in paths:
            with self.subTest(path=path):
                for client in (anon, owner, draft_owner):
                    response = client.get(path)
                    self._assert_player_error(response, status=404)
                    self.assertNotIn(b"NESTED_PREVIEW_ASSET", response.data)
                    self.assertNotIn(b"MIXED_PREVIEW_ASSET", response.data)
                    self.assertNotIn(b"DRAFT_NESTED", response.data)
                    self.assertNotIn(b"DRAFTSECRET", response.data)
                    response.close()

    def test_preview_shaped_filenames_that_are_not_components_still_serve(self):
        response = self.app.test_client().get("/game-asset/r3c-pub/_preview_session.js")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"PREVIEW_JS_FILENAME", response.data)
        self._assert_no_session_cookie(response)

        backup = self.app.test_client().get(
            "/game-asset/r3c-pub/_preview_session_backup/game.js"
        )
        self.addCleanup(backup.close)
        self.assertEqual(backup.status_code, 200)
        self.assertIn(b"PREVIEW_BACKUP", backup.data)

    def test_real_preview_route_still_requires_the_handle_and_cookie(self):
        owner = self._login("r3c_draft_owner")
        play = owner.get("/games/r3c-draft/play")
        self.addCleanup(play.close)
        match = re.search(r'<iframe[^>]+src="([^"]+)"', play.get_data(as_text=True), re.S)
        self.assertIsNotNone(match)
        bootstrap = owner.get(urlsplit(match.group(1)).path, follow_redirects=False)
        self.addCleanup(bootstrap.close)
        preview_path = urlsplit(bootstrap.headers["Location"]).path
        frame = owner.get(preview_path)
        self.addCleanup(frame.close)
        self._assert_player_document(frame)
        self.assertIn(b"DRAFTSECRET", frame.data)
        self.assertNotIn("allow-same-origin", frame.headers.get("Content-Security-Policy", ""))

        anon = self.app.test_client()
        denied = anon.get(preview_path)
        self.addCleanup(denied.close)
        self._assert_player_error(denied, status=404)

    def test_worker_nested_preview_still_has_zero_origin_fetches(self):
        token = "a" * 40
        rows = _run_worker((
            f"/game-asset/draft/foo/_preview_session/{token}/game.js",
            f"/game-asset/draft/foo/_PREVIEW_SESSION/{token}/game.js",
            f"/game-asset/draft/foo/_pre%76iew_session/{token}/game.js",
            f"/game-asset/draft/foo/%5fpreview_session/{token}/game.js",
            f"/game-asset/pub/_PREVIEW_SESSION/{token}/game.js",
            "/game-asset/draft/_preview_session.js",
            "/game-asset/draft/_preview_session_backup/game.js",
        ))
        nested = rows[:5]
        for row in nested:
            with self.subTest(path=row["path"]):
                self.assertEqual(row["status"], 404)
                self.assertEqual(row["fetches"], 0)
                self.assertFalse(row["cookie"])
                self.assertNotIn("allow-same-origin", row["csp"])
        for row in rows[5:]:
            with self.subTest(path=row["path"]):
                self.assertIn(row["status"], {200, 404})
                if row["status"] == 404:
                    self.assertEqual(row["fetches"], 0)


class Wave2C141PlayerErrorCspTests(_R3CPrefixedAppMixin, unittest.TestCase):
    """CBG-SEC-141: leftover 3xx/4xx player errors use the Worker fail-closed CSP."""

    def test_error_csp_string_matches_worker_fail_closed(self):
        from app.routes.api_play import PLAYER_ERROR_CSP

        self.assertEqual(PLAYER_ERROR_CSP, WORKER_FAIL_CLOSED_CSP)
        text = DEPLOYABLE_WORKER.read_text(encoding="utf-8")
        self.assertIn(WORKER_FAIL_CLOSED_CSP, text)

    def test_leftover_slash_and_missing_slug_errors_use_fail_closed_csp(self):
        logged = self._login("r3c_pub_owner")
        paths = (
            "/upload//play-frame/r3c-pub",
            "/upload///play-frame/r3c-pub",
            "/upload/play-frame/missing",
            "/upload/play-frame/r3c-pub/",
            "/UPLOAD/play-frame/r3c-pub",
            "/upload/game-asset/r3c-pub/game.js/",
            "/upload/game-asset/r3c-pub/%252f/game.js",
        )
        for path in paths:
            with self.subTest(path=path):
                response = logged.get(path)
                self._assert_player_error(response)
                self.assertNotIn("script-src 'self'", response.headers.get("Content-Security-Policy", ""))
                response.close()


class Wave2C142SetCookieOn308404Tests(_R3CPrefixedAppMixin, unittest.TestCase):
    """CBG-SEC-142: leftover 308/404 player-like paths must not mint the Portal session."""

    def test_logged_in_leftover_308_and_404_have_no_set_cookie(self):
        logged = self._login("r3c_pub_owner")
        dash = logged.get("/upload/dashboard")
        self.addCleanup(dash.close)
        self.assertEqual(dash.status_code, 200)

        paths = (
            "/upload//play-frame/r3c-pub",
            "/upload///play-frame/r3c-pub",
            "/upload/%2f/play-frame/r3c-pub",
            "/upload/play-frame/missing",
            "/UPLOAD/play-frame/r3c-pub",
            "/Upload/play-frame/r3c-pub",
            "/upload/play-frame/r3c-pub/",
            "/upload/game-asset/r3c-pub/game.js/",
            "/upload/game-asset/r3c-pub/%252f/game.js",
            "/upload/game-asset/r3c-pub/foo/_preview_session/tok/game.js",
        )
        for path in paths:
            with self.subTest(path=path):
                get_resp = logged.get(path)
                self._assert_player_error(get_resp)
                get_resp.close()
                head_resp = logged.head(path)
                self._assert_no_session_cookie(head_resp)
                self.assertNotIn(head_resp.status_code, {301, 302, 303, 307, 308})
                head_resp.close()

        still = logged.get("/upload/dashboard")
        self.addCleanup(still.close)
        self.assertEqual(still.status_code, 200)

    def test_anon_leftover_paths_do_not_create_a_session_cookie(self):
        client = self.app.test_client()
        for path in (
            "/upload//play-frame/r3c-pub",
            "/UPLOAD/play-frame/missing",
            "/upload/play-frame/no-such-game",
        ):
            with self.subTest(path=path):
                response = client.get(path)
                self._assert_player_error(response)
                response.close()


class Wave2CWorkerLockstepTests(unittest.TestCase):
    def test_fixture_and_deployable_still_match_reviewed_digest(self):
        self.assertNotEqual(FIXTURE_WORKER.resolve(), DEPLOYABLE_WORKER.resolve())
        fixture = hashlib.sha256(FIXTURE_WORKER.read_bytes()).hexdigest()
        deployable = hashlib.sha256(DEPLOYABLE_WORKER.read_bytes()).hexdigest()
        self.assertEqual(fixture, REVIEWED_PLAYER_WORKER_SHA256)
        self.assertEqual(deployable, REVIEWED_PLAYER_WORKER_SHA256)
        text = DEPLOYABLE_WORKER.read_text(encoding="utf-8")
        self.assertIn("child-src 'none'", text)
        self.assertIn(WORKER_FAIL_CLOSED_CSP, text)
        self.assertIn("/^_preview_session(?:\\/|$)/i", text)
        self.assertIn('/^_preview_session$/i.test(part)', text)
        self.assertNotIn("allow-same-origin", text)
        self.assertIn("%(?:00|0[1-9a-f]|1[0-9a-f]|25|2e|2f|5c|7f)", text)


if __name__ == "__main__":
    unittest.main()
