"""Wave-2 LOOP-2 Round 2 Lane C: player sandbox / CSP encoding and error paths.

IDs CBG-SEC-078 – CBG-SEC-082. Playwright is blocked; effects are proven with
the Flask test client and a Node execution of the deployable Worker.
"""
from __future__ import annotations

import base64
import inspect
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
    assert_reviewed_worker_pair,
)

SANDBOX_FORBIDDEN = (
    "allow-same-origin",
    "allow-forms",
    "allow-popups",
    "allow-top-navigation",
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


def _fresh_env(storage: str) -> None:
    os.environ.update({
        "STORAGE_ROOT": storage,
        "DATABASE_PATH": str(Path(storage) / "r2c-player.sqlite3"),
        "SECRET_KEY": "r2c-player-security-test-key-32chars!!",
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


class _R2CAppMixin:
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(config.STORAGE)
        cls.secret = cls.storage / "SECRET_SHOULD_NOT_LEAK.txt"
        cls.secret.write_text("TOPSECRET", encoding="utf-8")
        cls._create_game(
            "r2c-pub",
            "published",
            "r2c_pub_owner",
            "<!doctype html><html><head></head><body>LIVE</body></html>",
        )
        cls._create_game(
            "r2c-draft",
            "draft",
            "r2c_draft_owner",
            "<!doctype html><html><head></head><body>DRAFTSECRET</body></html>",
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _create_game(cls, slug, status, username, html):
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        now = iso()
        public_id = secrets.token_hex(10)
        game_dir = cls.storage / "games" / public_id / "v1"
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "index.html").write_text(html, encoding="utf-8")
        (game_dir / "game.js").write_text("window.gameLoaded=true", encoding="utf-8")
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
                    "r2c",
                    "r2c",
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
                    (game_dir / "index.html").relative_to(cls.storage).as_posix(),
                    now,
                    owner["id"],
                ),
            )
        return game_dir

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

    def _assert_player_error(self, response, *, status=None):
        if status is not None:
            self.assertEqual(response.status_code, status)
        else:
            self.assertGreaterEqual(response.status_code, 400)
        self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
        self.assertEqual(response.get_data(), b"Player resource unavailable.")
        self.assertIn("text/plain", response.content_type)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertFalse(response.headers.get("Location"))
        self.assertNotIn(b"Redirecting", response.data)
        self.assertNotIn(b"TOPSECRET", response.data)
        self.assertNotIn(b"DRAFTSECRET", response.data)
        header = response.headers.get("Content-Security-Policy", "")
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
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertFalse(response.headers.get("Location"))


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
    body: (await r.text()).slice(0, 120),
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


class Wave2C078MergeSlashRedirectTests(_R2CAppMixin, unittest.TestCase):
    """CBG-SEC-078: Werkzeug merge_slashes 308 HTML on player surfaces."""

    def test_double_slash_play_frame_is_not_unsandboxed_html(self):
        client = self.app.test_client()
        logged = self._login("r2c_pub_owner")
        paths = (
            "/play-frame//r2c-pub",
            "/play-frame///r2c-pub",
            "/play-frame//javascript:alert(1)",
            "/play-frame////evil.example",
            "/play-frame//r2c-pub%0d%0aSet-Cookie:%20pwn=1",
            "/game-asset/r2c-pub//game.js",
            "/game-asset/r2c-pub///game.js",
            "/game-asset//r2c-pub/game.js",
            "/game-asset/r2c-pub/%2f/game.js",
            "/game-asset/r2c-pub//index.html",
        )
        for path in paths:
            with self.subTest(path=path):
                response = client.get(path)
                self._assert_player_error(response, status=404)
                response.close()
                logged_resp = logged.get(path)
                self._assert_player_error(logged_resp, status=404)
                logged_resp.close()

    def test_head_double_slash_is_also_fail_closed(self):
        response = self.app.test_client().head("/play-frame//r2c-pub")
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(response.status_code, {200, 301, 302, 303, 307, 308})
        self.assertFalse(response.headers.get("Location"))
        self.assertNotIn("Set-Cookie", response.headers)
        parsed = parse_csp(response.headers.get("Content-Security-Policy", ""))
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-ancestors"), "'none'")
        self.assertNotIn("allow-same-origin", response.headers.get("Content-Security-Policy", ""))

    def test_078_collapse_is_pinned_even_when_merge_slashes_is_off(self):
        """r2 HTTP 404 can come from merge_slashes=False alone; pin the 3xx rewrite."""
        from app.routes.api_play import _final_player_headers

        src = inspect.getsource(_final_player_headers)
        self.assertIn("300 <= resp.status_code < 400", src)
        self.assertIn("resp.status_code = 404", src)
        self.assertIn("Location", src)
        self.assertIn("Player resource unavailable.", src)
        factory = (ROOT / "app" / "factory.py").read_text(encoding="utf-8")
        self.assertIn("merge_slashes = False", factory)
        self.assertTrue(self.app.url_map.merge_slashes is False)

    def test_canonical_player_paths_still_serve(self):
        frame = self.app.test_client().get("/play-frame/r2c-pub")
        self.addCleanup(frame.close)
        self._assert_player_document(frame)
        self.assertIn(b"LIVE", frame.data)
        asset = self.app.test_client().get("/game-asset/r2c-pub/game.js")
        self.addCleanup(asset.close)
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"gameLoaded", asset.data)
        self.assertNotIn("Set-Cookie", asset.headers)

    def test_worker_rejects_empty_path_segments_without_origin_fetch(self):
        rows = _run_worker((
            "/play-frame//math-game",
            "/game-asset/math-game//game.js",
            "/play-frame/math-game/",
            "/play-frame%2fmath-game",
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


class Wave2C079PreviewCaseTests(_R2CAppMixin, unittest.TestCase):
    """CBG-SEC-079: Flask preview marker is case-sensitive; Worker case-folds deny."""

    def _preview_paths(self):
        owner = self._login("r2c_draft_owner")
        play = owner.get("/games/r2c-draft/play")
        self.addCleanup(play.close)
        match = re.search(r'<iframe[^>]+src="([^"]+)"', play.get_data(as_text=True), re.S)
        self.assertIsNotNone(match)
        bootstrap = owner.get(urlsplit(match.group(1)).path, follow_redirects=False)
        self.addCleanup(bootstrap.close)
        location = bootstrap.headers["Location"]
        preview_path = urlsplit(location).path
        handle = preview_path.split("/_preview_session/", 1)[1]
        return owner, handle, preview_path

    def test_mixed_case_preview_marker_does_not_publish_a_draft(self):
        owner, handle, preview_path = self._preview_paths()
        frame = owner.get(preview_path)
        self.addCleanup(frame.close)
        self._assert_player_document(frame)
        self.assertIn(b"DRAFTSECRET", frame.data)

        anon = self.app.test_client()
        self.assertEqual(anon.get("/play-frame/r2c-draft").status_code, 404)
        encoded = f"/play-frame/r2c-draft/%5fpreview_session/{handle}"
        encoded_frame = owner.get(encoded)
        self.addCleanup(encoded_frame.close)
        self._assert_player_document(encoded_frame)
        self.assertIn(b"DRAFTSECRET", encoded_frame.data)
        anon_encoded = anon.get(encoded)
        self.addCleanup(anon_encoded.close)
        self._assert_player_error(anon_encoded, status=404)

        mixed = (
            f"/play-frame/r2c-draft/_PREVIEW_SESSION/{handle}",
            f"/play-frame/r2c-draft/_Preview_Session/{handle}",
            f"/play-frame/r2c-draft/%5FPREVIEW_SESSION/{handle}",
            f"/game-asset/r2c-draft/_PREVIEW_SESSION/{handle}/game.js",
            f"/game-asset/r2c-draft/_Preview_Session/{handle}/game.js",
        )
        for path in mixed:
            with self.subTest(path=path):
                for client in (owner, anon):
                    response = client.get(path)
                    self._assert_player_error(response, status=404)
                    response.close()

    def test_worker_still_denies_preview_paths_case_insensitively(self):
        token = "a" * 40
        rows = _run_worker((
            f"/game-asset/draft/_preview_session/{token}/game.js",
            f"/game-asset/draft/_PREVIEW_SESSION/{token}/game.js",
            f"/game-asset/draft/_Preview_Session/{token}/game.js",
            f"/game-asset/draft/%5fpreview_session/{token}/game.js",
            f"/game-asset/draft/%5FPREVIEW_SESSION/{token}/game.js",
            f"/play-frame/draft/_preview_session/{token}",
        ))
        for row in rows:
            with self.subTest(path=row["path"]):
                self.assertEqual(row["status"], 404)
                self.assertEqual(row["fetches"], 0)
                self.assertFalse(row["cookie"])
                self.assertNotIn("allow-same-origin", row["csp"])


class Wave2C080SurfaceKindTests(_R2CAppMixin, unittest.TestCase):
    """CBG-SEC-080: player_surface_kind vs substring / encoding classifiers."""

    def test_substring_and_case_paths_keep_portal_csp(self):
        client = self.app.test_client()
        portal_paths = (
            "/x/play-frame/y",
            "/explore/play-frame/",
            "/play-frame-not-a-player",
            "/PLAY-FRAME/r2c-pub",
            "/Play-Frame/r2c-pub",
            "/GAME-ASSET/r2c-pub/game.js",
            "/./play-frame/r2c-pub",
        )
        for path in portal_paths:
            with self.subTest(path=path):
                response = client.get(path)
                self.addCleanup(response.close)
                self.assertEqual(response.status_code, 404)
                header = response.headers.get("Content-Security-Policy", "")
                self.assertIn("script-src 'self'", header)
                self.assertNotIn("sandbox allow-scripts allow-pointer-lock", header)
                self.assertNotIn("allow-same-origin", header)
                self.assertIn(b"portal.js", response.data)
                self.assertNotEqual(response.get_data(), b"Player resource unavailable.")
                if path.upper().startswith("/PLAY-FRAME") or path.upper().startswith("/GAME-ASSET"):
                    self.assertNotIn("Set-Cookie", response.headers)

    def test_encoded_player_prefix_is_still_the_player_surface(self):
        from app.routes.api_play import player_surface_kind

        self.assertEqual(player_surface_kind("/play-frame/r2c-pub"), "frame")
        self.assertEqual(player_surface_kind("/game-asset/r2c-pub/game.js"), "asset")
        self.assertEqual(player_surface_kind("/x/play-frame/y"), "")
        self.assertEqual(player_surface_kind("/PLAY-FRAME/r2c-pub"), "")
        self.assertEqual(player_surface_kind("/play-frame//r2c-pub"), "frame")
        self.assertEqual(player_surface_kind("/%70lay-frame/r2c-pub"), "frame")
        self.assertEqual(player_surface_kind("/play-frame%2fr2c-pub"), "frame")

        client = self.app.test_client()
        for path in ("/%70lay-frame/r2c-pub", "/play-frame%2fr2c-pub"):
            with self.subTest(path=path):
                response = client.get(path)
                self.addCleanup(response.close)
                self._assert_player_document(response)
                self.assertIn(b"LIVE", response.data)

        slash = client.get("/play-frame//r2c-pub")
        self.addCleanup(slash.close)
        self._assert_player_error(slash)


class Wave2C081PathJailTests(_R2CAppMixin, unittest.TestCase):
    """CBG-SEC-081: playable_entry / asset encodings cannot escape the version tree."""

    def test_encoded_asset_traversal_is_404_not_secret(self):
        client = self.app.test_client()
        paths = (
            "/game-asset/r2c-pub/../SECRET_SHOULD_NOT_LEAK.txt",
            "/game-asset/r2c-pub/%2e%2e/SECRET_SHOULD_NOT_LEAK.txt",
            "/game-asset/r2c-pub/%2E%2E/SECRET_SHOULD_NOT_LEAK.txt",
            "/game-asset/r2c-pub/%252e%252e/SECRET_SHOULD_NOT_LEAK.txt",
            "/game-asset/r2c-pub/..%2fSECRET_SHOULD_NOT_LEAK.txt",
            "/game-asset/r2c-pub/game.js%00.txt",
            "/game-asset/r2c-pub/%00game.js",
            "/play-frame/r2c-pub/../SECRET_SHOULD_NOT_LEAK.txt",
            "/play-frame/%2e%2e",
            "/game-asset/r2c-pub/index.html",
            "/game-asset/r2c-pub/INDEX.HTML",
        )
        for path in paths:
            with self.subTest(path=path):
                response = client.get(path)
                self.assertNotEqual(response.status_code, 200, path)
                self.assertNotIn(b"TOPSECRET", response.data)
                self.assertNotIn("Set-Cookie", response.headers)
                self.assertNotIn("allow-same-origin", response.headers.get("Content-Security-Policy", ""))
                response.close()

    def test_playable_entry_escape_and_nul_are_404(self):
        from app.db import execute, get_db

        client = self.app.test_client()
        payloads = (
            "/etc/passwd",
            "../SECRET_SHOULD_NOT_LEAK.txt",
            str(self.secret),
            "..",
            ".",
            "index.html\x00.txt",
            "index.html\x00",
            "index.html/../SECRET_SHOULD_NOT_LEAK.txt",
            "%2e%2e/SECRET",
        )
        for value in payloads:
            with self.subTest(playable_entry=value):
                with get_db() as db:
                    execute(
                        db,
                        "UPDATE game_versions SET playable_entry = ? WHERE game_id = "
                        "(SELECT id FROM games WHERE slug = ?)",
                        (value, "r2c-pub"),
                    )
                response = client.get("/play-frame/r2c-pub")
                self.assertEqual(response.status_code, 404, response.data[:80])
                self.assertNotIn(b"TOPSECRET", response.data)
                self.assertNotIn(b"root:", response.data)
                self._assert_player_error(response, status=404)
                response.close()
        with get_db() as db:
            execute(
                db,
                "UPDATE game_versions SET playable_entry = 'index.html' WHERE game_id = "
                "(SELECT id FROM games WHERE slug = ?)",
                ("r2c-pub",),
            )
        ok = client.get("/play-frame/r2c-pub")
        self.addCleanup(ok.close)
        self._assert_player_document(ok)
        self.assertIn(b"LIVE", ok.data)

    def test_in_tree_playable_entry_swap_keeps_sandbox(self):
        from app.db import execute, get_db

        with get_db() as db:
            execute(
                db,
                "UPDATE game_versions SET playable_entry = 'game.js' WHERE game_id = "
                "(SELECT id FROM games WHERE slug = ?)",
                ("r2c-pub",),
            )
        try:
            response = self.app.test_client().get("/play-frame/r2c-pub")
            self.addCleanup(response.close)
            self._assert_player_document(response)
            self.assertIn(b"gameLoaded", response.data)
            self.assertNotIn(b"TOPSECRET", response.data)
        finally:
            with get_db() as db:
                execute(
                    db,
                    "UPDATE game_versions SET playable_entry = 'index.html' WHERE game_id = "
                    "(SELECT id FROM games WHERE slug = ?)",
                    ("r2c-pub",),
                )


class Wave2C082ErrorLeakageTests(_R2CAppMixin, unittest.TestCase):
    """CBG-SEC-082: player 4xx/5xx do not leak framework HTML, secrets, or cookies."""

    def test_injected_500_is_generic_plaintext_without_cookie(self):
        from app.routes import api_play

        original = api_play._force_player_base

        def boom(html, base_href):
            raise RuntimeError("SECRET_KEY=supersecret TRACEBACK /etc/passwd")

        api_play._force_player_base = boom
        try:
            logged = self._login("r2c_pub_owner")
            response = logged.get("/play-frame/r2c-pub")
            self.addCleanup(response.close)
            self._assert_player_error(response, status=500)
            self.assertNotIn(b"supersecret", response.data)
            self.assertNotIn(b"Traceback", response.data)
            self.assertNotIn(b"RuntimeError", response.data)
            self.assertNotIn(b"SECRET_KEY", response.data)
        finally:
            api_play._force_player_base = original

    def test_method_and_html_asset_errors_stay_locked_down(self):
        logged = self._login("r2c_pub_owner")
        posted = logged.post("/play-frame/r2c-pub", data={"csrf_token": "x"})
        self.addCleanup(posted.close)
        self._assert_player_error(posted, status=405)
        html_asset = logged.get("/game-asset/r2c-pub/index.html")
        self.addCleanup(html_asset.close)
        self._assert_player_error(html_asset, status=415)
        missing = logged.get("/play-frame/no-such-game")
        self.addCleanup(missing.close)
        self._assert_player_error(missing, status=404)

    def test_worker_fail_closed_500_has_child_src_and_no_cookie(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js is required for Worker execution tests")
        encoded = base64.b64encode(DEPLOYABLE_WORKER.read_bytes()).decode("ascii")
        harness = f"""
const mod = await import("data:text/javascript;base64,{encoded}");
const response = await mod.default.fetch(
  new Request("https://play.classboardgames.com/play-frame/math-game"),
  {{
    ORIGIN_BASE_URL: "https://classboardgames.com/upload",
    PLAYER_MOUNT_PATH: "/",
    PORTAL_ORIGINS: "https://ignored.example/path, https://*.wild.example",
  }}
);
console.log(JSON.stringify({{
  status: response.status,
  csp: response.headers.get("content-security-policy") || "",
  cookie: response.headers.get("set-cookie") || "",
  body: await response.text(),
}}));
"""
        completed = subprocess.run(
            [node, "--input-type=module", "-"],
            input=harness,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], 500)
        self.assertFalse(result["cookie"])
        parsed = parse_csp(result["csp"])
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-ancestors"), "'none'")
        self.assertNotIn("allow-same-origin", result["csp"])
        self.assertNotIn("Traceback", result["body"])
        self.assertNotIn("SECRET", result["body"])


class Wave2CWorkerLockstepTests(unittest.TestCase):
    def test_fixture_and_deployable_still_match_reviewed_digest(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )
        text = DEPLOYABLE_WORKER.read_text(encoding="utf-8")
        self.assertIn("child-src 'none'", text)
        self.assertIn("/^_preview_session(?:\\/|$)/i", text)
        self.assertIn('/^_preview_session$/i.test(part)', text)
        self.assertNotIn("allow-same-origin", text)


if __name__ == "__main__":
    unittest.main()
