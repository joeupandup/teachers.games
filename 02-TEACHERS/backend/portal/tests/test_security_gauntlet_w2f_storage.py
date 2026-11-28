"""WAVE-2 LANE F: storage jail, publish atomicity, permissions, quarantine.

Confirmed classes: CBG-SEC-033..037. Tests are written to fail closed on the
original PoCs and on encoding/layer/order mutations of those PoCs.
"""
from __future__ import annotations

import io
import os
import stat
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "gauntlet-w2f.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-secret-key-32chars!!",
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
        "LEGACY_STORAGE_ROOTS": "",
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _zip_bytes(files):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


class _PortalHarness:
    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, path, data=None, client=None, **kwargs):
        client = client or self.client
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf(client)
        return client.post(path, data=payload, **kwargs)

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

    def _login(self, username, client=None):
        client = client or self.client
        response = self._post(
            "/login", {"login": username, "password": "SecurePass!23"}, client=client
        )
        response.close()
        return client

    def _licence_id(self):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]

    def _publish_html(self, client, title, html=None):
        response = self._post(
            "/dashboard/games/new",
            {
                "title": title,
                "ingest_path": "paste",
                "html": html
                or "<!DOCTYPE html><html><body><h1>live</h1><script src='game.js'></script></body></html>",
                "licence_id": str(self._licence_id()),
                "action": "publish",
                "ownership_attested": "1",
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302, response.data[:300])
        response.close()
        from app.db import fetchone, get_db

        slug = title.lower().replace(" ", "-")
        with get_db() as db:
            return fetchone(db, "SELECT * FROM games WHERE slug = ?", (slug,))


class StoragePathUnitTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import storage_paths
        from app import config

        self.sp = storage_paths
        self.root = Path(config.STORAGE).resolve()
        self.games = self.root / "games"
        self.games.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_resolve_rejects_traversal_encodings_and_absolute_keys(self):
        samples = (
            "../secret",
            "games/../secret",
            "games/foo/../../etc/passwd",
            "/etc/passwd",
            "//etc/passwd",
            "C:/Windows/win.ini",
            r"games\..\secret",
            "games/foo\x00/bar",
            "",
            ".",
            "..",
            "games/foo/..",
            "games/foo/../v1/index.html",
        )
        for key in samples:
            with self.subTest(key=key):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_storage_path(key, root=self.root, legacy_roots=[])

    def test_build_storage_key_rejects_path_bearing_components(self):
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.build_storage_key("games", "../escape", 1, "index.html")
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.build_storage_key("games", "abc", 1, "../index.html")
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.build_storage_key("games", "abc/def", 1, "index.html")

    def test_overbroad_legacy_roots_cannot_read_absolute_files(self):
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(
                "/etc/passwd", root=self.root, legacy_roots=[Path("/")]
            )
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(
                "/etc/passwd", root=self.root, legacy_roots=[Path("/etc")]
            )
        nested = Path("/old/cpanel/account/storage")
        # A deep configured root still cannot expose files outside it.
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(
                "/etc/passwd", root=self.root, legacy_roots=[nested]
            )

    def test_path_for_database_rejects_outside_absolute_paths(self):
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.path_for_database(
                "/etc/passwd", root=self.root, preserve_legacy_absolute=False
            )
        outside = Path(self._tmp.name).resolve().parent / "w2f-outside-key.txt"
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.path_for_database(
                outside, root=self.root, preserve_legacy_absolute=False
            )

    def test_resolve_does_not_follow_symlinks_inside_or_outside_storage(self):
        target_dir = self.games / "aabbccddeeff0011" / "v1"
        target_dir.mkdir(parents=True)
        (target_dir / "index.html").write_text("<html>own</html>", encoding="utf-8")
        outside = Path(self._tmp.name).resolve().parent / "w2f-outside-secret.txt"
        outside.write_text("OUTSIDE", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True) if hasattr(Path, "unlink") else None)
        try:
            outside.write_text("OUTSIDE", encoding="utf-8")
        except OSError:
            pass
        sibling = self.games / "SECRET.txt"
        sibling.write_text("TOPSECRET", encoding="utf-8")

        outside_link = target_dir / "out.html"
        outside_link.symlink_to(outside)
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(
                "games/aabbccddeeff0011/v1/out.html", root=self.root, legacy_roots=[]
            )

        inner_link = target_dir / "sib.html"
        inner_link.symlink_to(sibling)
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(
                "games/aabbccddeeff0011/v1/sib.html", root=self.root, legacy_roots=[]
            )

    def test_game_dir_rejects_path_fragments(self):
        for public_id in (
            "../escape_pub",
            "../../escape_pub",
            "foo/../bar",
            "foo/bar",
            "../quarantine/pwn",
            "..",
            ".",
            "",
            "abc/def",
            "has\\slash",
            "bad\x00id",
        ):
            with self.subTest(public_id=public_id):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.game_dir(public_id, root=self.root)

        allowed = self.sp.game_dir("real-colour-rush", root=self.root)
        self.assertEqual(allowed, (self.games / "real-colour-rush").resolve())
        hyphen = self.sp.game_dir("game_alice_0001", root=self.root)
        self.assertTrue(str(hyphen).startswith(str(self.games.resolve())))

    def test_resolve_under_game_version_rejects_sibling_keys(self):
        public_id = "aabbccddeeff0011"
        version_dir = self.games / public_id / "v1"
        version_dir.mkdir(parents=True)
        html = version_dir / "index.html"
        html.write_text("<html>own</html>", encoding="utf-8")
        sibling = self.games / "SECRET.txt"
        sibling.write_text("TOPSECRET", encoding="utf-8")
        other = self.games / "otherpub" / "v1"
        other.mkdir(parents=True)
        (other / "index.html").write_text("<html>other</html>", encoding="utf-8")

        own = self.sp.resolve_under_game_version(
            "games/aabbccddeeff0011/v1/index.html", public_id, 1, root=self.root
        )
        self.assertEqual(own.resolve(), html.resolve())
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_under_game_version(
                "games/SECRET.txt", public_id, 1, root=self.root
            )
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_under_game_version(
                "games/otherpub/v1/index.html", public_id, 1, root=self.root
            )
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_under_game_version("games", public_id, 1, root=self.root)


class PlayerReadJailTests(_PortalHarness, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app, config

        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()
        self.storage = Path(config.STORAGE).resolve()
        self._create_user("alice")
        self._login("alice")
        self.game = self._publish_html(self.client, "Lane F Target")
        self.slug = self.game["slug"]
        self.public_id = self.game["public_id"]
        self.game_dir = self.storage / "games" / self.public_id / "v1"
        (self.game_dir / "game.js").write_text("window.v=1", encoding="utf-8")
        (self.game_dir / "style.css").write_text("body{color:navy}", encoding="utf-8")
        self.secret = self.storage / "games" / "SECRET_SHOULD_NOT_LEAK.txt"
        self.secret.write_text("TOPSECRET", encoding="utf-8")
        self.outside = Path(self._tmp.name).resolve().parent / "w2f-outside-secret.txt"
        self.outside.write_text("OUTSIDE", encoding="utf-8")

    def tearDown(self):
        try:
            self.outside.unlink()
        except FileNotFoundError:
            pass
        self._tmp.cleanup()

    def _set_version(self, **fields):
        from app.db import execute, get_db

        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values()) + [self.game["id"]]
        with get_db() as db:
            execute(
                db,
                f"UPDATE game_versions SET {assignments} WHERE game_id = ?",
                tuple(values),
            )

    def test_http_asset_traversal_corpus_is_404(self):
        paths = (
            f"/game-asset/{self.slug}/../SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/%2e%2e/SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/%2E%2E/SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/%2e%2e%2fSECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/foo/%2e%2e/%2e%2e/SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/%252e%252e/SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/..%2fSECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/..\\SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/game.js/../../SECRET_SHOULD_NOT_LEAK.txt",
            f"/game-asset/{self.slug}/C:/Windows/win.ini",
            f"/play-frame/{self.slug}/../SECRET_SHOULD_NOT_LEAK.txt",
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotEqual(response.status_code, 500, path)
                self.assertNotIn(b"TOPSECRET", response.data)
                self.assertNotIn(b"root:", response.data)
                if response.status_code == 200:
                    self.fail(f"traversal returned 200 for {path}")
                response.close()

        ok = self.client.get(f"/game-asset/{self.slug}/game.js")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"window.v=1", ok.data)
        ok.close()

    def test_nul_in_asset_path_is_404_not_500(self):
        response = self.client.get(f"/game-asset/{self.slug}/game.js%00.txt")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"TOPSECRET", response.data)
        response.close()

        from app.routes import api_play
        from werkzeug.exceptions import HTTPException

        with self.app.test_request_context("/"):
            with self.assertRaises(HTTPException) as raised:
                api_play._safe_under(self.game_dir.resolve(), "game.js\x00.css")
            self.assertEqual(raised.exception.code, 404)
            with self.assertRaises(HTTPException) as raised:
                api_play._safe_under(self.game_dir.resolve(), "\x00game.js")
            self.assertEqual(raised.exception.code, 404)
            with self.assertRaises(HTTPException) as raised:
                api_play._safe_under(self.game_dir.resolve(), "/etc/passwd")
            self.assertEqual(raised.exception.code, 404)
            with self.assertRaises(HTTPException) as raised:
                api_play._safe_under(self.game_dir.resolve(), "../SECRET_SHOULD_NOT_LEAK.txt")
            self.assertEqual(raised.exception.code, 404)

    def test_playable_entry_cannot_escape_version_tree(self):
        payloads = (
            "/etc/passwd",
            str(self.outside),
            "../../SECRET_SHOULD_NOT_LEAK.txt",
            str(self.secret),
            "../v1/game.js",
            "style.css/../../SECRET_SHOULD_NOT_LEAK.txt",
        )
        for value in payloads:
            with self.subTest(playable_entry=value):
                self._set_version(playable_entry=value)
                response = self.client.get(f"/play-frame/{self.slug}")
                self.assertEqual(response.status_code, 404, response.data[:120])
                self.assertNotIn(b"TOPSECRET", response.data)
                self.assertNotIn(b"OUTSIDE", response.data)
                self.assertNotIn(b"root:", response.data)
                response.close()
        self._set_version(playable_entry="index.html")
        ok = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"live", ok.data)
        ok.close()

    def test_html_path_cannot_retarget_root_to_sibling_or_directory(self):
        other = self.storage / "games" / "otherpub" / "v1"
        other.mkdir(parents=True)
        (other / "index.html").write_text("<html>OTHERGAME</html>", encoding="utf-8")
        (other / "hidden.js").write_text("secret_other=1", encoding="utf-8")

        self._set_version(html_path="games/SECRET_SHOULD_NOT_LEAK.txt")
        response = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"TOPSECRET", response.data)
        response.close()
        source = self.client.get(f"/games/{self.slug}/source")
        self.assertNotIn(b"TOPSECRET", source.data)
        source.close()

        self._set_version(
            html_path="games/otherpub/v1/index.html", playable_entry="index.html"
        )
        response = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"OTHERGAME", response.data)
        response.close()
        asset = self.client.get(f"/game-asset/{self.slug}/hidden.js")
        self.assertEqual(asset.status_code, 404)
        self.assertNotIn(b"secret_other=1", asset.data)
        asset.close()

        self._set_version(html_path="games")
        broad = self.client.get(f"/game-asset/{self.slug}/{self.public_id}/v1/game.js")
        self.assertEqual(broad.status_code, 404)
        broad.close()
        leaked = self.client.get(f"/game-asset/{self.slug}/SECRET_SHOULD_NOT_LEAK.txt")
        self.assertEqual(leaked.status_code, 404)
        self.assertNotIn(b"TOPSECRET", leaked.data)
        leaked.close()

        self._set_version(
            html_path="games/SECRET_SHOULD_NOT_LEAK.txt",
            playable_entry="/etc/passwd",
        )
        combined = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(combined.status_code, 404)
        self.assertNotIn(b"TOPSECRET", combined.data)
        self.assertNotIn(b"root:", combined.data)
        combined.close()

        self._set_version(
            html_path=f"games/{self.public_id}/v1/index.html",
            playable_entry="index.html",
        )

    def test_symlinks_in_served_tree_are_not_followed(self):
        leak = self.game_dir / "leak.css"
        leak.symlink_to("/etc/passwd")
        response = self.client.get(f"/game-asset/{self.slug}/leak.css")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"root:", response.data)
        response.close()

        downloaded = self.client.get(f"/download/{self.slug}.zip")
        self.assertEqual(downloaded.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(downloaded.data)) as archive:
            names = archive.namelist()
            self.assertNotIn("leak.css", names)
            for name in names:
                payload = archive.read(name)
                self.assertNotIn(b"root:", payload)
                self.assertNotIn(b"TOPSECRET", payload)
        downloaded.close()
        leak.unlink()

        sib = self.game_dir / "sib.css"
        sib.symlink_to(self.secret)
        response = self.client.get(f"/game-asset/{self.slug}/sib.css")
        self.assertEqual(response.status_code, 404)
        response.close()
        downloaded = self.client.get(f"/download/{self.slug}.zip")
        with zipfile.ZipFile(io.BytesIO(downloaded.data)) as archive:
            self.assertNotIn("sib.css", archive.namelist())
            for name in archive.namelist():
                self.assertNotIn(b"TOPSECRET", archive.read(name))
        downloaded.close()
        sib.unlink()

        index = self.game_dir / "index.html"
        original = index.read_bytes()
        index.unlink()
        other = self.storage / "games" / "otherpub" / "v1"
        other.mkdir(parents=True, exist_ok=True)
        (other / "index.html").write_text("<html>OTHERGAME</html>", encoding="utf-8")
        index.symlink_to(other / "index.html")
        response = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"OTHERGAME", response.data)
        response.close()
        index.unlink()
        index.write_bytes(original)


class WriteJailTests(_PortalHarness, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app, config

        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()
        self.storage = Path(config.STORAGE).resolve()
        self._create_user("alice")
        self._login("alice")

    def tearDown(self):
        self._tmp.cleanup()

    def test_store_version_files_rejects_traversing_public_id(self):
        from app.routes import dashboard as dashboard_routes
        from app.services.game_validate import validate_html_document
        from app.storage_paths import StoragePathError

        form = {
            "html": "<!DOCTYPE html><html><body>escape</body></html>",
            "ingest_path": "paste",
        }
        validation = validate_html_document(form["html"])
        games_root = (self.storage / "games").resolve()
        outside_probe = self.storage.parent / "escape_pub"
        self.addCleanup(
            lambda: __import__("shutil").rmtree(outside_probe, ignore_errors=True)
        )
        for public_id in (
            "../escape_pub",
            "../../escape_pub",
            "foo/../bar",
            "../quarantine/pwn",
            "foo/bar",
        ):
            with self.subTest(public_id=public_id):
                with self.assertRaises(StoragePathError):
                    dashboard_routes._store_version_files(
                        public_id, 1, form, None, dict(validation)
                    )
                with self.assertRaises(StoragePathError):
                    dashboard_routes._pending_marker_path(public_id, 1)
        self.assertFalse(outside_probe.exists())
        self.assertFalse((self.storage / "escape_pub").exists())
        self.assertFalse((self.storage / "quarantine" / "pwn").exists())
        # A valid hex id still installs under games/.
        html_path, *_rest = dashboard_routes._store_version_files(
            "aabbccddeeff0011", 1, form, None, dict(validation)
        )
        html_path = Path(html_path).resolve()
        html_path.relative_to(games_root / "aabbccddeeff0011" / "v1")
        self.assertTrue(html_path.is_file())
        self.assertFalse(html_path.is_symlink())

    def test_store_version_files_rejects_public_id_symlink(self):
        from app.routes import dashboard as dashboard_routes
        from app.services.game_validate import validate_html_document
        from app.storage_paths import StoragePathError

        form = {
            "html": "<!DOCTYPE html><html><body>escape</body></html>",
            "ingest_path": "paste",
        }
        validation = validate_html_document(form["html"])
        outside = Path(self._tmp.name).resolve().parent / "w2f-symlink-target"
        outside.mkdir(exist_ok=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        alias = self.storage / "games" / "aabbccddeeff0044"
        alias.symlink_to(outside)
        with self.assertRaises(StoragePathError):
            dashboard_routes._store_version_files(
                "aabbccddeeff0044", 1, form, None, dict(validation)
            )
        self.assertEqual(list(outside.rglob("*")), [])

    def test_thumbnail_write_is_jailed_to_games_public_id(self):
        from app.routes import dashboard as dashboard_routes
        from app.storage_paths import StoragePathError

        png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
            b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.assertRaises(StoragePathError):
            dashboard_routes._store_thumbnail("../escape_thumb", png, ".png")
        stored = dashboard_routes._store_thumbnail("aabbccddeeff0099", png, ".png")
        from app.storage_paths import resolve_storage_path

        path = resolve_storage_path(stored)
        path.resolve().relative_to(
            (self.storage / "games" / "aabbccddeeff0099").resolve()
        )


class PublishAtomicityTests(_PortalHarness, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app, config

        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()
        self.storage = Path(config.STORAGE).resolve()
        self._create_user("alice")
        self._login("alice")
        self.game = self._publish_html(self.client, "Atomic Pointer")

    def tearDown(self):
        self._tmp.cleanup()

    def test_concurrent_replace_code_keeps_pointer_on_complete_tree(self):
        from app.db import fetchone, get_db

        game_id = self.game["id"]
        slug = self.game["slug"]
        public_id = self.game["public_id"]
        results = []
        errors = []
        reader_failures = []
        stop = threading.Event()

        def reader():
            client = self.app.test_client()
            while not stop.is_set():
                response = client.get(f"/play-frame/{slug}")
                body = response.data
                if response.status_code != 200 or (
                    b"<html" not in body.lower() and b"<!doctype" not in body.lower()
                ):
                    reader_failures.append((response.status_code, body[:80]))
                response.close()

        def worker(index):
            try:
                client = self.app.test_client()
                self._login("alice", client=client)
                html = (
                    f"<!DOCTYPE html><html><body id='c{index}'>"
                    f"<h1>complete-{index}</h1></body></html>"
                )
                response = self._post(
                    f"/dashboard/games/{game_id}/edit",
                    {
                        "action": "replace_code",
                        "ingest_path": "paste",
                        "html": html,
                        "changelog": f"concurrent {index}",
                        "ownership_attested": "1",
                    },
                    client=client,
                    content_type="multipart/form-data",
                )
                results.append(response.status_code)
                response.close()
            except Exception as exc:  # pragma: no cover - thread boundary
                errors.append(repr(exc))

        reader_thread = threading.Thread(target=reader)
        reader_thread.start()
        workers = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join()
        stop.set()
        reader_thread.join()

        self.assertEqual(errors, [])
        self.assertTrue(all(status == 302 for status in results), results)
        self.assertEqual(reader_failures, [])

        with get_db() as db:
            game = fetchone(db, "SELECT current_version FROM games WHERE id = ?", (game_id,))
            rows = db.execute(
                "SELECT version_number FROM game_versions WHERE game_id = ? "
                "ORDER BY version_number",
                (game_id,),
            ).fetchall()
        numbers = [row[0] for row in rows]
        self.assertEqual(numbers, list(range(1, numbers[-1] + 1)))
        self.assertEqual(len(numbers), len(set(numbers)))
        self.assertEqual(game["current_version"], numbers[-1])
        live = self.storage / "games" / public_id / f"v{game['current_version']}"
        self.assertTrue((live / "index.html").is_file())
        self.assertFalse((live / "index.html").is_symlink())
        frame = self.client.get(f"/play-frame/{slug}")
        self.assertEqual(frame.status_code, 200)
        self.assertIn(b"complete-", frame.data)
        frame.close()


class PermissionAndQuarantineTests(_PortalHarness, unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app, config

        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.client = self.app.test_client()
        self.storage = Path(config.STORAGE).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def test_version_files_are_not_world_writable_even_with_umask_zero(self):
        from app.routes import dashboard as dashboard_routes
        from app.services.game_validate import extract_zip_to, validate_html_document

        form = {
            "html": "<!DOCTYPE html><html><body>perm</body></html>",
            "ingest_path": "paste",
        }
        validation = validate_html_document(form["html"])
        old = os.umask(0)
        try:
            html_path, *_rest = dashboard_routes._store_version_files(
                "aabbccddeeff0022", 1, form, None, dict(validation)
            )
            html_path = Path(html_path)
            self.assertFalse(stat.S_IMODE(html_path.stat().st_mode) & 0o022)
            self.assertFalse(stat.S_IMODE(html_path.parent.stat().st_mode) & 0o022)
            marker = dashboard_routes._pending_marker_path("aabbccddeeff0022", 1)
            self.assertTrue(marker.is_file())
            self.assertFalse(stat.S_IMODE(marker.stat().st_mode) & 0o022)

            dest = self.storage / "extract_perm"
            extract_zip_to(
                _zip_bytes(
                    [
                        ("index.html", "<!DOCTYPE html><html></html>"),
                        ("app.js", "window.x=1"),
                    ]
                ),
                dest,
            )
            self.assertFalse(stat.S_IMODE((dest / "app.js").stat().st_mode) & 0o022)
        finally:
            os.umask(old)

    def test_portal_does_not_create_or_write_quarantine(self):
        from app import config

        quarantine = Path(config.STORAGE) / "quarantine"
        self.assertFalse(
            quarantine.exists(),
            "Portal must not mkdir storage/quarantine; rejected bytes are not persisted",
        )
        self._create_user("alice")
        self._login("alice")
        rejected = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Traversal",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (
                    io.BytesIO(
                        _zip_bytes(
                            [
                                ("index.html", "<!DOCTYPE html><html></html>"),
                                ("../escape.js", "x"),
                            ]
                        )
                    ),
                    "bad.zip",
                ),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(rejected.status_code, 200)
        rejected.close()
        self.assertFalse(quarantine.exists())
        if quarantine.exists():
            self.assertEqual(list(quarantine.rglob("*")), [])


if __name__ == "__main__":
    unittest.main()
