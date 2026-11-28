"""WAVE-2 LOOP-2 round 2 Lane F: storage tree escape / corruption / half-publish.

Round-1 CBG-SEC-033..037 is MET; do not re-report those IDs.
Quarantine remains unwired (QUARANTINE_DECISION.md).

093  extract dest merge / kind-owner root / ZIP extra against dest
094  encoding in stored keys; overlong playable_entry must 404 not 500
095  case-variant public_id aliases (macOS vs Linux)
096  substring games/ and v1 vs v10 — exact key components
097  remix copy is jailed; CSRF remix copies nothing
"""
from __future__ import annotations

import inspect
import io
import os
import re
import sys
import tempfile
import threading
import unittest
import zipfile
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

HTML = b"<!doctype html><html><body>Play</body></html>"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "gauntlet-r2f.sqlite3"),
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


def _bind_storage(path):
    """Point every config alias at *path* after other tests reloaded app.*."""
    from app import config
    from app import storage_paths
    from app.routes import dashboard

    target = Path(path)
    originals = (config.STORAGE, storage_paths.config.STORAGE, dashboard.config.STORAGE)
    config.STORAGE = target
    storage_paths.config.STORAGE = target
    dashboard.config.STORAGE = target
    return originals


def _restore_storage(originals):
    from app import config
    from app import storage_paths
    from app.routes import dashboard

    config.STORAGE, storage_paths.config.STORAGE, dashboard.config.STORAGE = originals


def _zip_bytes(files):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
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


class ExtractDestAtomicityTests(unittest.TestCase):
    """CBG-SEC-093 — ZIP extra / merge / game_dir dest cannot half-publish."""

    def test_nonempty_dest_is_not_merged(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "stage"
                dest.mkdir()
                leftover = dest / "leftover.js"
                leftover.write_text("LEAK", encoding="utf-8")
                payload = _zip_bytes([("index.html", HTML), ("app.js", b"x=1")])
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(payload, dest)
                self.assertIn("empty", str(raised.exception).lower())
                self.assertEqual(leftover.read_text(encoding="utf-8"), "LEAK")
                self.assertFalse((dest / "index.html").exists())
                self.assertFalse((dest / "app.js").exists())
            finally:
                _restore_storage(originals)

    def test_extract_refuses_kind_owner_root(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                games = Path(tmp) / "games"
                owner = games / "aabbccddeeff0093"
                version = owner / "v9"
                version.mkdir(parents=True)
                (version / "index.html").write_text("KEEP ME", encoding="utf-8")
                payload = _zip_bytes([("index.html", HTML), ("app.js", b"x=1")])
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(payload, owner)
                self.assertIn("storage root", str(raised.exception).lower())
                self.assertEqual((version / "index.html").read_text(encoding="utf-8"), "KEEP ME")
                self.assertFalse((owner / "index.html").exists())
                self.assertFalse((owner / "app.js").exists())
            finally:
                _restore_storage(originals)

    def test_zip64_and_unicode_extra_do_not_escape_dest(self):
        import struct
        from app.services.game_validate import extract_zip_to, validate_zip_bytes
        from tests.test_security_gauntlet_w2a_archive import _inject_zip64_records

        payload = _inject_zip64_records(
            _zip_bytes([("index.html", HTML), ("app.js", b"window.ok=1")])
        )
        self.assertFalse(validate_zip_bytes(payload)["ok"])

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            info = zipfile.ZipInfo("ok.js")
            unicode_name = "../escape.js"
            extra = (
                struct.pack("<HHBL", 0x7075, 5 + len(unicode_name.encode()), 1, zlib.crc32(b"ok.js") & 0xFFFFFFFF)
                + unicode_name.encode()
            )
            info.extra = extra
            archive.writestr(info, b"ESCAPE")
        extra_zip = buffer.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "out"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists() and any(dest.rglob("*")))
                self.assertFalse((Path(tmp) / "escape.js").exists())

                extra_dest = Path(tmp) / "uextra"
                with zipfile.ZipFile(io.BytesIO(extra_zip)) as archive:
                    effective_names = set(archive.namelist())
                if "../escape.js" in effective_names:
                    # zipfile now honors 0x7075 on supported Python 3.12.
                    self.assertFalse(validate_zip_bytes(extra_zip)["ok"])
                    with self.assertRaises(ValueError):
                        extract_zip_to(extra_zip, extra_dest)
                    self.assertFalse(extra_dest.exists())
                else:
                    self.assertEqual(effective_names, {"index.html", "ok.js"})
                    self.assertTrue(validate_zip_bytes(extra_zip)["ok"])
                    extract_zip_to(extra_zip, extra_dest)
                    names = {p.name for p in extra_dest.rglob("*") if p.is_file()}
                    self.assertEqual(names, {"index.html", "ok.js"})
                    self.assertEqual((extra_dest / "ok.js").read_bytes(), b"ESCAPE")
                self.assertFalse((Path(tmp) / "escape.js").exists())
                self.assertFalse((extra_dest.parent / "escape.js").exists())
            finally:
                _restore_storage(originals)

    def test_empty_fresh_dest_inventory_matches_members(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "fresh"
                extract_zip_to(_zip_bytes([("index.html", HTML), ("app.js", b"x")]), dest)
                written = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
                self.assertEqual(written, {"index.html", "app.js"})
            finally:
                _restore_storage(originals)


class StoredKeyEncodingTests(unittest.TestCase):
    """CBG-SEC-094 / 096 — encoded keys and substring games/ v1 vs v10."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import config
        from app import storage_paths

        self.sp = storage_paths
        self.root = Path(config.STORAGE).resolve()
        self.games = self.root / "games"
        self.games.mkdir(parents=True, exist_ok=True)
        self.pid = "aabbccddeeff0094"
        version = self.games / self.pid / "v1"
        version.mkdir(parents=True)
        (version / "index.html").write_text("OWN", encoding="utf-8")
        (self.games / "SECRET.txt").write_text("TOPSECRET", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_percent_controls_and_whitespace_keys_are_rejected(self):
        samples = (
            f"games/{self.pid}/v1/%2e%2e/SECRET.txt",
            f"games/{self.pid}/v1/index.html%00.txt",
            f"games/{self.pid}/v1/index.html\n",
            f" games/{self.pid}/v1/index.html",
            f"games/{self.pid}/v1/index.html ",
            f"games/{self.pid}/v1/index.html\t",
            f"games/{self.pid}/v1/\x01index.html",
        )
        for key in samples:
            with self.subTest(key=key):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_storage_path(key, root=self.root, legacy_roots=[])
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_under_game_version(
                        key, self.pid, 1, root=self.root, legacy_roots=[]
                    )

    def test_substring_games_and_v10_are_not_v1(self):
        traps = (
            f"uploads/games/{self.pid}/v1/index.html",
            f"notgames/{self.pid}/v1/index.html",
            f"games2/{self.pid}/v1/index.html",
            f"Xgames/{self.pid}/v1/index.html",
            f"games/{self.pid}/v10/index.html",
            f"games/{self.pid}/v1extra/index.html",
            f"games/{self.pid}x/v1/index.html",
            "games",
            f"games/{self.pid}/v1",
        )
        for key in traps:
            with self.subTest(key=key):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_under_game_version(
                        key, self.pid, 1, root=self.root, legacy_roots=[]
                    )
        own = self.sp.resolve_under_game_version(
            f"games/{self.pid}/v1/index.html", self.pid, 1, root=self.root
        )
        self.assertEqual(own.read_text(encoding="utf-8"), "OWN")
        # Naive startswith('games/'+id+'/v1') without a component boundary
        # accepts v10. Exact parts must not.
        self.assertTrue(
            f"games/{self.pid}/v10/index.html".startswith(f"games/{self.pid}/v1")
        )
        self.assertFalse(
            self.sp._relative_key_has_exact_prefix(
                f"games/{self.pid}/v10/index.html",
                ("games", self.pid, "v1"),
            )
        )

    def test_mixed_case_kind_is_not_games(self):
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_under_game_version(
                f"GAMES/{self.pid}/v1/index.html", self.pid, 1, root=self.root
            )


class PublicIdCaseCollisionTests(unittest.TestCase):
    """CBG-SEC-095 — mixed-case public_id cannot alias another game tree."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import config
        from app import storage_paths

        self.sp = storage_paths
        self.root = Path(config.STORAGE).resolve()
        (self.root / "games").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_mixed_case_public_id_is_rejected(self):
        for public_id in ("CafeBabe00000001", "DEADBEEF00000002", "Real-Colour-Rush"):
            with self.subTest(public_id=public_id):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.safe_public_id(public_id)
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.game_dir(public_id, root=self.root)

    def test_mixed_case_guard_is_lower_and_case_sensitive_regex_and_dirent(self):
        """Regex-only or dirent-only still rejects CafeBabe; pin every layer."""
        src = inspect.getsource(self.sp.safe_public_id)
        self.assertIn("text != text.lower()", src)
        self.assertFalse(bool(self.sp._PUBLIC_ID_RE.flags & re.IGNORECASE))
        self.assertEqual(
            self.sp._PUBLIC_ID_RE.pattern, r"^[a-z0-9][a-z0-9_-]{0,127}$"
        )
        kind = inspect.getsource(self.sp.kind_dir)
        self.assertIn("_reject_casefold_collision", kind)
        self.assertIn("_require_exact_dirent", kind)

    def test_casefold_sibling_is_rejected_even_if_lowercase_requested(self):
        planted = self.root / "games" / "CafeBabe00000095"
        planted.mkdir()
        (planted / "marker").write_text("A", encoding="utf-8")
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.game_dir("cafebabe00000095", root=self.root)
        self.assertEqual((planted / "marker").read_text(encoding="utf-8"), "A")

    def test_concurrent_case_variant_store_does_not_share_tree(self):
        from app.routes import dashboard as dashboard_routes
        from app.services.game_validate import validate_html_document

        form_a = {"html": "<!DOCTYPE html><html><body>one</body></html>", "ingest_path": "paste"}
        form_b = {"html": "<!DOCTYPE html><html><body>TWO</body></html>", "ingest_path": "paste"}
        val_a = validate_html_document(form_a["html"])
        val_b = validate_html_document(form_b["html"])
        results = []

        def run(label, public_id, form, validation):
            try:
                dashboard_routes._store_version_files(
                    public_id, 1, form, None, dict(validation)
                )
                results.append((label, "ok"))
            except Exception as exc:
                results.append((label, type(exc).__name__))

        threads = [
            threading.Thread(target=run, args=("A", "CafeBabe00000002", form_a, val_a)),
            threading.Thread(target=run, args=("B", "cafebabe00000002", form_b, val_b)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertTrue(all(status != "ok" for _label, status in results if _label == "A"), results)
        ok_b = [row for row in results if row == ("B", "ok")]
        self.assertEqual(len(ok_b), 1, results)
        listing = os.listdir(self.root / "games")
        self.assertNotIn("CafeBabe00000002", listing)
        self.assertIn("cafebabe00000002", listing)


class PlayerEncodingTests(_PortalHarness, unittest.TestCase):
    """CBG-SEC-094 — overlong/encoded playable_entry and asset_path are 404, not 500."""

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
        self.game = self._publish_html(self.client, "Round Two Frame")
        self.slug = self.game["slug"]
        self.pid = self.game["public_id"]
        self.game_dir = self.storage / "games" / self.pid / "v1"
        (self.game_dir / "game.js").write_text("window.v=1", encoding="utf-8")

    def tearDown(self):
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

    def test_overlong_playable_entry_is_404_not_500(self):
        self._set_version(playable_entry="A" * 8000)
        response = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"Traceback", response.data)
        self.assertEqual(response.data, b"Player resource unavailable.")
        response.close()
        self._set_version(playable_entry="index.html")
        ok = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"live", ok.data)
        ok.close()

    def test_whitespace_and_percent_playable_entry_are_404(self):
        for value in ("index.html\n", "index.html ", "index.html%00.txt", "INDEX.HTML"):
            with self.subTest(playable_entry=value):
                self._set_version(playable_entry=value)
                response = self.client.get(f"/play-frame/{self.slug}")
                self.assertEqual(response.status_code, 404, value)
                response.close()
        self._set_version(playable_entry="index.html")

    def test_case_variant_asset_path_is_404(self):
        response = self.client.get(f"/game-asset/{self.slug}/GAME.JS")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"window.v=1", response.data)
        response.close()
        ok = self.client.get(f"/game-asset/{self.slug}/game.js")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"window.v=1", ok.data)
        ok.close()

    def test_encoded_asset_paths_are_404_not_500(self):
        paths = (
            f"/game-asset/{self.slug}/game.js%00.txt",
            f"/game-asset/{self.slug}/game.js%c0%80.txt",
            f"/game-asset/{self.slug}/game.js%c0%af.txt",
            f"/game-asset/{self.slug}/" + "A" * 8000 + ".js",
            f"/game-asset/{self.slug}/%2e%2e/SECRET.txt",
        )
        for path in paths:
            with self.subTest(path=path[:80]):
                response = self.client.get(path)
                self.assertNotEqual(response.status_code, 500, path)
                self.assertEqual(response.status_code, 404)
                response.close()


class RemixCopyTests(_PortalHarness, unittest.TestCase):
    """CBG-SEC-097 — remix copies only the jailed parent tree; CSRF copies nothing."""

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
        self.parent = self._publish_html(self.client, "Remix Source")
        (self.storage / "games" / self.parent["public_id"] / "v1" / "game.js").write_text(
            "window.parent=1", encoding="utf-8"
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_remix_without_csrf_does_not_copy_files(self):
        before = {
            p.as_posix()
            for p in (self.storage / "games").rglob("*")
            if p.is_file()
        }
        response = self.client.post(f"/dashboard/games/{self.parent['id']}/remix-from")
        self.assertEqual(response.status_code, 400)
        response.close()
        after = {
            p.as_posix()
            for p in (self.storage / "games").rglob("*")
            if p.is_file()
        }
        self.assertEqual(before, after)
        listing = os.listdir(self.storage / "games")
        self.assertEqual(listing, [self.parent["public_id"]])

    def test_csrf_remix_writes_only_under_new_public_id(self):
        from app.db import fetchone, get_db

        parent_root = self.storage / "games" / self.parent["public_id"]
        parent_html = (parent_root / "v1" / "index.html").read_bytes()
        response = self._post(f"/dashboard/games/{self.parent['id']}/remix-from")
        self.assertEqual(response.status_code, 302, response.data[:200])
        location = response.headers.get("Location", "")
        response.close()
        with get_db() as db:
            remix = fetchone(
                db,
                "SELECT * FROM games WHERE parent_game_id = ?",
                (self.parent["id"],),
            )
        self.assertIsNotNone(remix)
        self.assertNotEqual(remix["public_id"], self.parent["public_id"])
        self.assertRegex(remix["public_id"], r"^[0-9a-f]{16}$")
        remix_root = self.storage / "games" / remix["public_id"]
        self.assertTrue((remix_root / "v1" / "index.html").is_file())
        self.assertEqual((remix_root / "v1" / "index.html").read_bytes(), parent_html)
        self.assertEqual((parent_root / "v1" / "index.html").read_bytes(), parent_html)
        self.assertTrue(str(remix_root.resolve()).startswith(str((self.storage / "games").resolve())))
        self.assertIn("/edit", location)
        self.assertFalse((self.storage / "quarantine").exists())
        self.assertEqual(
            sorted(os.listdir(self.storage / "games")),
            sorted([self.parent["public_id"], remix["public_id"]]),
        )


class QuarantineStillUnwiredTests(_PortalHarness, unittest.TestCase):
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

    def test_portal_still_does_not_mkdir_quarantine(self):
        from app.storage_paths import StoragePathError, kind_dir

        self.assertFalse((self.storage / "quarantine").exists())
        with self.assertRaises(StoragePathError):
            kind_dir("quarantine", "aabbccddeeff0097", root=self.storage)
        self._create_user("alice")
        self._login("alice")
        rejected = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Traversal R2",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (
                    io.BytesIO(_zip_bytes([("index.html", HTML), ("../escape.js", b"x")])),
                    "bad.zip",
                ),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(rejected.status_code, 200)
        rejected.close()
        self.assertFalse((self.storage / "quarantine").exists())


if __name__ == "__main__":
    unittest.main()
