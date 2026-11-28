"""WAVE-2 LOOP-2 round 3 Lane F: extract dest / encoded keys / ZIP extra.

Round-1 CBG-SEC-033..037 and round-2 CBG-SEC-093..097 are MET; do not re-report.
Quarantine remains unwired (QUARANTINE_DECISION.md).

153  unread ZIP tail (068) must not land in extract dest, including directory members
154  extra 0x0001 on directory entries still ZIP64
155  mixed-case leftovers / mixed-case kind dest aliases
156  percent-decoding and path-encoding keys cannot collapse onto a real file
157  exclusive extract dest mutations: STORAGE, kind dirs, vN, `..` / `.`
"""
from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

HTML = b"<!doctype html><html><body>Play</body></html>"
HIDDEN_TAIL = b"HIDDEN_TAIL_NOT_INSPECTED"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "gauntlet-r3f.sqlite3"),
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


def _load_storage_alias_modules():
    """Import every Portal module that holds a config.STORAGE alias."""
    from app import config, db, factory, storage_paths  # noqa: F401
    from app.routes import api_play, dashboard, public, terminal  # noqa: F401
    from app.services import auth_service, game_validate, mailer, rate_limit  # noqa: F401
    return (
        config,
        storage_paths,
        db,
        factory,
        api_play,
        dashboard,
        public,
        terminal,
        auth_service,
        game_validate,
        mailer,
        rate_limit,
    )


def _storage_alias_objects():
    """Unique config objects that currently expose STORAGE."""
    _load_storage_alias_modules()
    holders = []
    seen = set()
    for name, mod in list(sys.modules.items()):
        if mod is None:
            continue
        if name == "app" or name == "app.config":
            if hasattr(mod, "STORAGE"):
                key = id(mod)
                if key not in seen:
                    seen.add(key)
                    holders.append(mod)
        if name == "app" or name.startswith("app."):
            cfg = getattr(mod, "config", None)
            if cfg is not None and hasattr(cfg, "STORAGE"):
                key = id(cfg)
                if key not in seen:
                    seen.add(key)
                    holders.append(cfg)
    return holders


def _bind_storage(path):
    """Point every config.STORAGE alias at *path* after other tests reloaded app.*."""
    target = Path(path)
    originals = []
    for obj in _storage_alias_objects():
        originals.append((obj, obj.STORAGE))
        obj.STORAGE = target
    return originals


def _restore_storage(originals):
    for obj, value in originals:
        obj.STORAGE = value


def _zip_bytes(files):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


def _pack_members(entries):
    """Build a ZIP from (name, payload, method, csize, fsize, crc_src[, extra])."""
    parts = bytearray()
    recs = []
    for item in entries:
        extra = b""
        if len(item) == 7:
            name, payload, method, csize, fsize, crc_src, extra = item
        else:
            name, payload, method, csize, fsize, crc_src = item
        name_b = name.encode("utf-8")
        crc = zlib.crc32(crc_src) & 0xFFFFFFFF
        offset = len(parts)
        parts.extend(
            struct.pack(
                "<4s2B4HL2L2H",
                b"PK\x03\x04",
                20,
                0,
                0,
                method,
                0,
                0,
                crc,
                csize,
                fsize,
                len(name_b),
                len(extra),
            )
        )
        parts.extend(name_b)
        parts.extend(extra)
        parts.extend(payload)
        recs.append((offset, name_b, crc, csize, fsize, method, extra))
    cd_start = len(parts)
    cd_blob = b""
    for offset, name_b, crc, csize, fsize, method, extra in recs:
        cd_blob += (
            struct.pack(
                "<4s4B4HL2L5H2L",
                b"PK\x01\x02",
                20,
                3,
                20,
                0,
                0,
                method,
                0,
                0,
                crc,
                csize,
                fsize,
                len(name_b),
                len(extra),
                0,
                0,
                0,
                0,
                offset,
            )
            + name_b
            + extra
        )
    parts.extend(cd_blob)
    parts.extend(
        struct.pack(
            "<4s4H2LH",
            b"PK\x05\x06",
            0,
            0,
            len(recs),
            len(recs),
            len(cd_blob),
            cd_start,
            0,
        )
    )
    return bytes(parts)


def _stored_prefix_lie(tail=HIDDEN_TAIL):
    prefix = b"window.SAFE=1;"
    payload = prefix + tail
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("a.js", payload, 0, len(payload), len(prefix), prefix),
        ]
    )


def _deflate_prefix_lie():
    prefix = b"window.SAFE=1;"
    full = prefix + b"new WebSocket('ws://evil.example/x')"
    raw = zlib.compress(full)[2:-4]
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("a.js", raw, 8, len(raw), len(prefix), prefix),
        ]
    )


def _directory_hidden_tail(tail=HIDDEN_TAIL):
    js = b"window.a=1"
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("assets/", tail, 0, len(tail), 0, b""),
            ("assets/a.js", js, 0, len(js), len(js), js),
        ]
    )


def _directory_zip64_extra(extra):
    js = b"window.a=1"
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("assets/", b"", 0, 0, 0, b"", extra),
            ("assets/a.js", js, 0, len(js), len(js), js),
        ]
    )


def _honest_zip():
    return _zip_bytes([("index.html", HTML), ("app.js", b"x=1")])


def _files_contain_tail(root: Path, needle=HIDDEN_TAIL) -> bool:
    if not root.exists():
        return False
    for path in root.rglob("*"):
        if path.is_file() and needle in path.read_bytes():
            return True
    return False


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


class StorageAliasBindTests(unittest.TestCase):
    def test_bind_storage_patches_every_config_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                holders = _storage_alias_objects()
                self.assertGreaterEqual(len(holders), 1)
                target = Path(tmp)
                for obj in holders:
                    self.assertEqual(Path(obj.STORAGE), target, msg=obj)
                from app.services import game_validate
                from app.routes import dashboard, api_play, public
                from app import storage_paths, config

                for obj in (
                    config,
                    storage_paths.config,
                    dashboard.config,
                    game_validate.config,
                    api_play.config,
                    public.config,
                ):
                    self.assertEqual(Path(obj.STORAGE), target)
            finally:
                _restore_storage(originals)


class CbgSec153UnreadZipTailDestTests(unittest.TestCase):
    """Unread ZIP tails (068) must not be written into extract dest."""

    def test_stored_size_lie_does_not_create_dest_or_write_tail(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        payload = _stored_prefix_lie()
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "tail-fresh"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
                self.assertFalse(_files_contain_tail(Path(tmp)))
            finally:
                _restore_storage(originals)

    def test_stored_size_lie_does_not_merge_into_nonempty_dest(self):
        from app.services.game_validate import extract_zip_to

        payload = _stored_prefix_lie()
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "stage"
                dest.mkdir()
                leftover = dest / "leftover.js"
                leftover.write_text("KEEP", encoding="utf-8")
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertEqual(leftover.read_text(encoding="utf-8"), "KEEP")
                self.assertFalse((dest / "a.js").exists())
                self.assertFalse((dest / "index.html").exists())
                self.assertFalse(_files_contain_tail(dest))
            finally:
                _restore_storage(originals)

    def test_deflate_size_lie_does_not_write_dest(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        payload = _deflate_prefix_lie()
        self.assertFalse(validate_zip_bytes(payload)["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "deflate-dest"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
            finally:
                _restore_storage(originals)

    def test_directory_claimed_empty_payload_is_rejected_and_not_extracted(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        payload = _directory_hidden_tail()
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(
                "size metadata" in item.lower() or "directory entry contains data" in item.lower()
                for item in result["errors"]
            ),
            result["errors"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "dir-tail"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
                self.assertFalse(_files_contain_tail(Path(tmp)))
            finally:
                _restore_storage(originals)

    def test_one_byte_directory_tail_still_rejected(self):
        from app.services.game_validate import validate_zip_bytes

        payload = _directory_hidden_tail(tail=b"X")
        self.assertFalse(validate_zip_bytes(payload)["ok"])


class CbgSec154Extra0001Tests(unittest.TestCase):
    """ZIP64 extra 0x0001 is banned on files and directory members."""

    def test_directory_zip64_extra_is_rejected_before_dest_create(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        extra = struct.pack("<HHQ", 0x0001, 8, 0)
        payload = _directory_zip64_extra(extra)
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any("ZIP64" in item for item in result["errors"]),
            result["errors"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "z64dir"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
            finally:
                _restore_storage(originals)

    def test_empty_and_sentinel_directory_0x0001_are_rejected(self):
        from app.services.game_validate import validate_zip_bytes

        samples = (
            struct.pack("<HH", 0x0001, 0),
            struct.pack("<HHQ", 0x0001, 8, 0xFFFFFFFF),
            struct.pack("<HH", 0x5455, 0) + struct.pack("<HHQ", 0x0001, 8, 0),
        )
        for extra in samples:
            with self.subTest(extra=extra[:8]):
                result = validate_zip_bytes(_directory_zip64_extra(extra))
                self.assertFalse(result["ok"], result)
                self.assertTrue(any("ZIP64" in item for item in result["errors"]), result["errors"])

    def test_ntfs_extra_on_directory_is_still_accepted(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        extra = struct.pack("<HH", 0x000A, 0)
        payload = _directory_zip64_extra(extra)
        result = validate_zip_bytes(payload)
        self.assertTrue(result["ok"], result)
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "ntfs-dir"
                extract_zip_to(payload, dest)
                names = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
                self.assertEqual(names, {"index.html", "assets/a.js"})
            finally:
                _restore_storage(originals)

    def test_directory_tail_plus_0x0001_does_not_create_dest(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        js = b"window.a=1"
        extra = struct.pack("<HHQ", 0x0001, 8, 0)
        payload = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("assets/", HIDDEN_TAIL, 0, len(HIDDEN_TAIL), 0, b"", extra),
                ("assets/a.js", js, 0, len(js), len(js), js),
            ]
        )
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "combo"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
                self.assertFalse(_files_contain_tail(Path(tmp)))
            finally:
                _restore_storage(originals)

    def test_file_member_0x0001_still_rejected(self):
        from app.services.game_validate import extract_zip_to, validate_zip_bytes

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            info = zipfile.ZipInfo("a.js")
            info.extra = struct.pack("<HH", 0x0001, 0)
            archive.writestr(info, b"window.a=1")
        payload = buffer.getvalue()
        self.assertFalse(validate_zip_bytes(payload)["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "file0001"
                with self.assertRaises(ValueError):
                    extract_zip_to(payload, dest)
                self.assertFalse(dest.exists())
            finally:
                _restore_storage(originals)


class CbgSec155MixedCaseLeftoverTests(unittest.TestCase):
    """Mixed-case leftovers cannot merge; mixed-case kind dest cannot alias games/."""

    def test_mixed_case_leftover_in_dest_is_not_merged(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "mixcase-dest"
                dest.mkdir()
                leftover = dest / "Leftover.js"
                leftover.write_text("KEEP", encoding="utf-8")
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(_honest_zip(), dest)
                self.assertIn("empty", str(raised.exception).lower())
                self.assertEqual(leftover.read_text(encoding="utf-8"), "KEEP")
                self.assertFalse((dest / "index.html").exists())
                self.assertFalse((dest / "app.js").exists())
            finally:
                _restore_storage(originals)

    def test_case_alias_dest_with_leftover_is_not_merged(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                planted = Path(tmp) / "OUT"
                planted.mkdir()
                leftover = planted / "Leftover.js"
                leftover.write_text("KEEP2", encoding="utf-8")
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), Path(tmp) / "out")
                self.assertEqual(leftover.read_text(encoding="utf-8"), "KEEP2")
                self.assertNotIn("index.html", os.listdir(planted))
            finally:
                _restore_storage(originals)

    def test_mixed_case_kind_dest_is_refused(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                games = Path(tmp) / "games"
                games.mkdir()
                marker = games / "keep-me"
                marker.write_text("A", encoding="utf-8")
                for name in ("Games", "GAMES", "uploads", "Uploads", "SOURCES"):
                    with self.subTest(name=name):
                        dest = Path(tmp) / name
                        with self.assertRaises(ValueError) as raised:
                            extract_zip_to(_honest_zip(), dest)
                        self.assertIn("kind", str(raised.exception).lower())
                self.assertEqual(marker.read_text(encoding="utf-8"), "A")
                self.assertFalse((games / "index.html").exists())
                listing = os.listdir(Path(tmp))
                self.assertNotIn("index.html", listing)
                self.assertNotIn("app.js", listing)
            finally:
                _restore_storage(originals)


class CbgSec156PercentDecodingKeyTests(unittest.TestCase):
    """Percent and path-encoding keys cannot alias the canonical file."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import config
        from app import storage_paths

        self.sp = storage_paths
        self.root = Path(config.STORAGE).resolve()
        self.pid = "aabbccddeeff0156"
        version = self.root / "games" / self.pid / "v1"
        version.mkdir(parents=True)
        (version / "index.html").write_text("OWN", encoding="utf-8")
        (self.root / "games" / "SECRET.txt").write_text("TOPSECRET", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_percent_keys_are_rejected(self):
        samples = (
            f"games/{self.pid}/v1/%2e%2e/SECRET.txt",
            f"games/{self.pid}/v1/%2e%2e%2fSECRET.txt",
            f"games/{self.pid}/v1/%252e%252e/SECRET.txt",
            f"games/{self.pid}/v1/index.html%00.txt",
            f"games/{self.pid}/v1/foo%bar.js",
            f"games/{self.pid}/v1/%67ame.js",
            f"..%2fgames/{self.pid}/v1/index.html",
        )
        for key in samples:
            with self.subTest(key=key):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.normalize_storage_key(key)
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_storage_path(key, root=self.root, legacy_roots=[])
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_under_game_version(
                        key, self.pid, 1, root=self.root, legacy_roots=[]
                    )

    def test_dot_slash_and_empty_components_cannot_collapse_onto_index(self):
        samples = (
            f"games/{self.pid}/v1/./index.html",
            f"games/{self.pid}/v1//index.html",
            f"games/{self.pid}/v1/index.html/",
            f"games/{self.pid}/./v1/index.html",
            f"games/{self.pid}/v1/foo/../index.html",
        )
        for key in samples:
            with self.subTest(key=key):
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.normalize_storage_key(key)
                with self.assertRaises(self.sp.StoragePathError):
                    self.sp.resolve_under_game_version(
                        key, self.pid, 1, root=self.root, legacy_roots=[]
                    )
        own = self.sp.resolve_under_game_version(
            f"games/{self.pid}/v1/index.html", self.pid, 1, root=self.root
        )
        self.assertEqual(own.read_text(encoding="utf-8"), "OWN")

    def test_unquote_then_resolve_cannot_read_secret(self):
        encoded = f"games/{self.pid}/v1/%2e%2e/SECRET.txt"
        decoded = unquote(encoded)
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_storage_path(decoded, root=self.root, legacy_roots=[])
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.resolve_under_game_version(
                decoded, self.pid, 1, root=self.root, legacy_roots=[]
            )

    def test_build_storage_key_rejects_percent_filename(self):
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.build_storage_key("games", self.pid, 1, "foo%bar.js")
        with self.assertRaises(self.sp.StoragePathError):
            self.sp.build_storage_key("games", self.pid, 1, "./index.html")


class CbgSec156PlayerPathEncodingTests(_PortalHarness, unittest.TestCase):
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
        self.game = self._publish_html(self.client, "Round Three Frame")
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

    def test_dot_and_percent_playable_entry_are_404(self):
        for value in ("./index.html", "index.html/", "%2e%2e", "index.html%00"):
            with self.subTest(playable_entry=value):
                self._set_version(playable_entry=value)
                response = self.client.get(f"/play-frame/{self.slug}")
                self.assertEqual(response.status_code, 404, value)
                self.assertNotIn(b"live", response.data)
                response.close()
        self._set_version(playable_entry="index.html")

    def test_combined_html_path_and_playable_entry_poison_is_404(self):
        self._set_version(
            html_path=f"games/{self.pid}/v1/./index.html",
            playable_entry="./index.html",
        )
        response = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"live", response.data)
        response.close()
        self._set_version(
            html_path=f"games/{self.pid}/v1/index.html",
            playable_entry="index.html",
        )

    def test_collapsing_html_path_is_404(self):
        for value in (
            f"games/{self.pid}/v1/./index.html",
            f"games/{self.pid}/v1//index.html",
            f"games/{self.pid}/v1/index.html/",
        ):
            with self.subTest(html_path=value):
                self._set_version(html_path=value)
                response = self.client.get(f"/play-frame/{self.slug}")
                self.assertEqual(response.status_code, 404, value)
                response.close()
        self._set_version(html_path=f"games/{self.pid}/v1/index.html")
        ok = self.client.get(f"/play-frame/{self.slug}")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"live", ok.data)
        ok.close()

    def test_dot_slash_asset_path_is_404(self):
        paths = (
            f"/game-asset/{self.slug}/./game.js",
            f"/game-asset/{self.slug}//game.js",
            f"/game-asset/{self.slug}/%2e/game.js",
            f"/game-asset/{self.slug}/%2e%2e/SECRET.txt",
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotEqual(response.status_code, 500, path)
                self.assertEqual(response.status_code, 404)
                response.close()
        ok = self.client.get(f"/game-asset/{self.slug}/game.js")
        self.assertEqual(ok.status_code, 200)
        self.assertIn(b"window.v=1", ok.data)
        ok.close()


class CbgSec157ExclusiveExtractDestTests(unittest.TestCase):
    """Exclusive dest refuses STORAGE, kind dirs, kind-owner, live vN, and `..` aliases."""

    def test_storage_root_is_not_an_extract_dest(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(_honest_zip(), Path(tmp))
                self.assertIn("storage root", str(raised.exception).lower())
                self.assertFalse((Path(tmp) / "index.html").exists())
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), Path(tmp) / ".")
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), Path(tmp) / "uploads" / ".." / ".")
            finally:
                _restore_storage(originals)

    def test_kind_directories_are_not_extract_dests(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                for kind in ("games", "uploads", "sources", "logs", "backups"):
                    dest = Path(tmp) / kind
                    dest.mkdir(exist_ok=True)
                    with self.subTest(kind=kind):
                        with self.assertRaises(ValueError) as raised:
                            extract_zip_to(_honest_zip(), dest)
                        self.assertIn("kind", str(raised.exception).lower())
                        self.assertFalse((dest / "index.html").exists())
                dotted = Path(tmp) / "uploads" / ".." / "games"
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), dotted)
                self.assertFalse((Path(tmp) / "games" / "index.html").exists())
            finally:
                _restore_storage(originals)

    def test_v10_V1_and_dotdot_kind_dests_are_refused(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                owner = Path(tmp) / "games" / "aabbccddeeff0157"
                (owner / "v1").mkdir(parents=True)
                (owner / "v1" / "index.html").write_text("KEEP", encoding="utf-8")
                (Path(tmp) / "uploads").mkdir()
                traps = (
                    owner / "v10",
                    owner / "V1",
                    Path(tmp) / "games" / ".." / "games",
                    Path(tmp) / "uploads" / ".." / "sources",
                    Path(tmp) / "logs" / "deadbeefdeadbeef",
                )
                for dest in traps:
                    with self.subTest(dest=str(dest)):
                        with self.assertRaises(ValueError):
                            extract_zip_to(_honest_zip(), dest)
                self.assertEqual(
                    (owner / "v1" / "index.html").read_text(encoding="utf-8"), "KEEP"
                )
                self.assertFalse((owner / "v10").exists())
                self.assertFalse((Path(tmp) / "games" / "index.html").exists())
                self.assertFalse((Path(tmp) / "sources" / "index.html").exists())
            finally:
                _restore_storage(originals)

    def test_kind_owner_and_version_dir_are_not_extract_dests(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                owner = Path(tmp) / "games" / "aabbccddeeff0157"
                version = owner / "v1"
                version.mkdir(parents=True)
                keep = version / "index.html"
                keep.write_text("KEEP ME", encoding="utf-8")
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), owner)
                self.assertEqual(keep.read_text(encoding="utf-8"), "KEEP ME")
                self.assertFalse((owner / "app.js").exists())
                empty_v2 = owner / "v2"
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(_honest_zip(), empty_v2)
                self.assertIn("version", str(raised.exception).lower())
                self.assertFalse(empty_v2.exists() and any(empty_v2.iterdir()))
                self.assertFalse((empty_v2 / "index.html").exists())
            finally:
                _restore_storage(originals)

    def test_staging_tmp_under_game_dir_still_extracts(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                owner = Path(tmp) / "games" / "aabbccddeeff0157"
                owner.mkdir(parents=True)
                dest = owner / ".v1-abcdef.tmp"
                extract_zip_to(_honest_zip(), dest)
                written = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
                self.assertEqual(written, {"index.html", "app.js"})
            finally:
                _restore_storage(originals)

    def test_fresh_non_kind_dest_still_extracts(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                dest = Path(tmp) / "fresh-out"
                extract_zip_to(_honest_zip(), dest)
                written = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
                self.assertEqual(written, {"index.html", "app.js"})
            finally:
                _restore_storage(originals)

    def test_symlink_and_file_dest_still_refused(self):
        from app.services.game_validate import extract_zip_to

        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                real = Path(tmp) / "real-empty"
                real.mkdir()
                link = Path(tmp) / "link-dest"
                os.symlink(real, link)
                with self.assertRaises(ValueError) as raised:
                    extract_zip_to(_honest_zip(), link)
                self.assertIn("symbolic link", str(raised.exception).lower())
                self.assertFalse(any(real.iterdir()))
                destf = Path(tmp) / "file-dest"
                destf.write_text("x", encoding="utf-8")
                with self.assertRaises(ValueError):
                    extract_zip_to(_honest_zip(), destf)
            finally:
                _restore_storage(originals)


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
            kind_dir("quarantine", "aabbccddeeff0157", root=self.storage)
        self._create_user("alice")
        self._login("alice")
        rejected = self._post(
            "/dashboard/games/new",
            {
                "title": "Rejected Traversal R3",
                "ingest_path": "static_zip",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "package": (
                    io.BytesIO(_directory_hidden_tail()),
                    "bad.zip",
                ),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(rejected.status_code, 200)
        rejected.close()
        self.assertFalse((self.storage / "quarantine").exists())
        self.assertFalse(_files_contain_tail(self.storage))
        games = self.storage / "games"
        if games.exists():
            self.assertFalse(any(games.rglob("*")))


if __name__ == "__main__":
    unittest.main()
