"""Wave-2 round-3 Lane A: archive ingest (CBG-SEC-128–132).

Round-2 classes, mutated: claimed size vs unread tail, extra 0x0001,
reserved components beyond ASCII `_preview_session`, NFKC/Mn names,
merge_slashes `//`, mixed-case/NFKC collisions, vacuous-test honesty.
"""
from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unicodedata
import unittest
import zipfile
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

from app.services.game_validate import (  # noqa: E402
    FORBIDDEN_ARCHIVE_PARTS,
    _safe_member,
    _zip_extra_has_zip64,
    extract_zip_to,
    validate_zip_bytes,
)
from tests.test_security_gauntlet_w2a_archive import (  # noqa: E402
    HTML,
    _closed,
    _zip_bytes,
)


SIZE_MISMATCH_NEEDLE = "size metadata"
ZIP64_NEEDLE = "ZIP64"
UNSAFE_NEEDLE = "Unsafe or forbidden path"
DUPLICATE_NEEDLE = "Duplicate archive path"
NETWORK_NEEDLE = b"new WebSocket('ws://evil.example/x')"
SAFE_JS = b"window.SAFE=1;"
EVIL_JS = SAFE_JS + NETWORK_NEEDLE


def _pack_members(entries, extras=None, local_extras=None, flag=0, slack_after=None):
    """Build a ZIP from (name, payload, method, csize, fsize, crc_src)."""
    extras = extras or {}
    local_extras = local_extras or {}
    slack_after = slack_after or {}
    parts = bytearray()
    recs = []
    for name, payload, method, csize, fsize, crc_src in entries:
        name_b = name.encode("utf-8")
        crc = zlib.crc32(crc_src) & 0xFFFFFFFF
        local_extra = local_extras.get(name, b"")
        offset = len(parts)
        parts.extend(
            struct.pack(
                "<4s2B4HL2L2H",
                b"PK\x03\x04",
                20,
                0,
                flag,
                method,
                0,
                0,
                crc,
                csize,
                fsize,
                len(name_b),
                len(local_extra),
            )
        )
        parts.extend(name_b)
        parts.extend(local_extra)
        parts.extend(payload)
        parts.extend(slack_after.get(name, b""))
        recs.append((offset, name_b, crc, csize, fsize, method, extras.get(name, b"")))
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
                flag,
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


def _pack_local_cd_size_mismatch(local_csize, local_fsize, cd_csize, cd_fsize, payload, crc_src, local_extra=b""):
    parts = bytearray()

    def add(name, body, method, local_c, local_f, cd_c, cd_f, crc_src, lex=b""):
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
                local_c,
                local_f,
                len(name_b),
                len(lex),
            )
        )
        parts.extend(name_b)
        parts.extend(lex)
        parts.extend(body)
        return offset, name_b, crc, cd_c, cd_f, method, b""

    recs = [
        add("index.html", HTML, 0, len(HTML), len(HTML), len(HTML), len(HTML), HTML),
        add("a.js", payload, 0, local_csize, local_fsize, cd_csize, cd_fsize, crc_src, local_extra),
    ]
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


def _stored_unread_tail():
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("a.js", SAFE_JS, 0, len(SAFE_JS), len(SAFE_JS), SAFE_JS),
        ],
        slack_after={"a.js": NETWORK_NEEDLE},
    )


def _stored_local_vs_cd_unread_tail():
    return _pack_local_cd_size_mismatch(
        len(EVIL_JS),
        len(EVIL_JS),
        len(SAFE_JS),
        len(SAFE_JS),
        EVIL_JS,
        SAFE_JS,
    )


def _deflate_unread_tail():
    compressor = zlib.compressobj(level=6, wbits=-15)
    chunk1 = compressor.compress(SAFE_JS) + compressor.flush(zlib.Z_SYNC_FLUSH)
    chunk2 = compressor.compress(NETWORK_NEEDLE) + compressor.flush(zlib.Z_FINISH)
    return _pack_members(
        [
            ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
            ("a.js", chunk1, 8, len(chunk1), len(SAFE_JS), SAFE_JS),
        ],
        slack_after={"a.js": chunk2},
    )


def _data_descriptor_zip():
    """Honest flag 0x8: local sizes 0, descriptor after payload, CD sizes real."""
    parts = bytearray()
    recs = []
    for name, body in (("index.html", HTML), ("a.js", b"window.a=1")):
        name_b = name.encode("utf-8")
        crc = zlib.crc32(body) & 0xFFFFFFFF
        offset = len(parts)
        parts.extend(
            struct.pack(
                "<4s2B4HL2L2H",
                b"PK\x03\x04",
                20,
                0,
                0x8,
                0,
                0,
                0,
                0,
                0,
                0,
                len(name_b),
                0,
            )
        )
        parts.extend(name_b)
        parts.extend(body)
        parts.extend(struct.pack("<4sLLL", b"PK\x07\x08", crc, len(body), len(body)))
        recs.append((offset, name_b, crc, len(body)))
    cd_start = len(parts)
    cd_blob = b""
    for offset, name_b, crc, size in recs:
        cd_blob += (
            struct.pack(
                "<4s4B4HL2L5H2L",
                b"PK\x01\x02",
                20,
                3,
                20,
                0,
                0x8,
                0,
                0,
                0,
                crc,
                size,
                size,
                len(name_b),
                0,
                0,
                0,
                0,
                0,
                offset,
            )
            + name_b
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


def _local_zip64_extra(payload=b"window.a=1", sentinel=False):
    extra = struct.pack("<HHQQ", 0x0001, 16, len(payload), len(payload))
    local_csize = 0xFFFFFFFF if sentinel else len(payload)
    local_fsize = 0xFFFFFFFF if sentinel else len(payload)
    return _pack_local_cd_size_mismatch(
        local_csize,
        local_fsize,
        len(payload),
        len(payload),
        payload,
        payload,
        local_extra=extra,
    )


def _extract_stays_inside(payload):
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "out"
        try:
            extract_zip_to(payload, dest)
        except ValueError:
            wrote = list(dest.rglob("*")) if dest.exists() else []
            return False, wrote, False
        leaked = (Path(tmp) / "escape.js").exists() or (Path(tmp) / "escape.html").exists()
        return True, list(dest.rglob("*")) if dest.exists() else [], leaked


def _js_payloads(dest: Path):
    return [path.read_bytes() for path in dest.rglob("*") if path.is_file() and path.suffix == ".js"]


class CbgSec128UnreadTailTests(unittest.TestCase):
    def test_stored_unread_tail_after_claimed_size_is_rejected(self):
        payload = _stored_unread_tail()
        self.assertIn(NETWORK_NEEDLE, payload)
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(SIZE_MISMATCH_NEEDLE in item.lower() for item in result["errors"]),
            result["errors"],
        )
        extracted, wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)
        self.assertFalse(any(path.suffix == ".js" and path.is_file() for path in wrote))

    def test_stored_local_size_lies_about_unread_tail(self):
        payload = _stored_local_vs_cd_unread_tail()
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        extracted, _wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_deflate_unread_tail_after_sync_flush_is_rejected(self):
        payload = _deflate_unread_tail()
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        extracted, _wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_one_byte_stored_slack_is_still_rejected(self):
        payload = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", SAFE_JS, 0, len(SAFE_JS), len(SAFE_JS), SAFE_JS),
            ],
            slack_after={"a.js": b"X"},
        )
        result = _closed(payload)
        self.assertFalse(result["ok"], result)

    def test_honest_stored_deflate_and_data_descriptor_still_match(self):
        stored = _closed(_zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]))
        self.assertTrue(stored["ok"], stored)
        deflated = _closed(
            _zip_bytes(
                [("index.html", HTML), ("a.js", b"window.a=1")],
                compression=zipfile.ZIP_DEFLATED,
            )
        )
        self.assertTrue(deflated["ok"], deflated)
        descriptor = _closed(_data_descriptor_zip())
        self.assertTrue(descriptor["ok"], descriptor)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            extract_zip_to(_zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]), dest)
            self.assertEqual((dest / "a.js").read_bytes(), b"window.a=1")
            self.assertFalse(any(NETWORK_NEEDLE in blob for blob in _js_payloads(dest)))


class CbgSec129LocalZip64ExtraTests(unittest.TestCase):
    def test_local_only_zip64_extra_is_rejected(self):
        payload = _local_zip64_extra(sentinel=False)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            info = archive.getinfo("a.js")
            self.assertNotIn(b"\x01\x00", (info.extra or b"")[:2])
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(ZIP64_NEEDLE in item or SIZE_MISMATCH_NEEDLE in item.lower() for item in result["errors"]),
            result["errors"],
        )

    def test_local_zip64_extra_with_size_sentinel_is_rejected(self):
        payload = _local_zip64_extra(sentinel=True)
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(ZIP64_NEEDLE in item or SIZE_MISMATCH_NEEDLE in item.lower() for item in result["errors"]),
            result["errors"],
        )

    def test_local_zip64_extra_with_empty_payload_is_rejected(self):
        payload = _pack_local_cd_size_mismatch(
            10,
            10,
            10,
            10,
            b"window.a=1",
            b"window.a=1",
            local_extra=struct.pack("<HH", 0x0001, 0),
        )
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any(ZIP64_NEEDLE in item for item in result["errors"]), result["errors"])

    def test_truncated_zip64_tag_after_ntfs_extra_is_rejected(self):
        ntfs = struct.pack("<HH", 0x000a, 4) + b"ABCD"
        self.assertFalse(_zip_extra_has_zip64(ntfs))
        self.assertTrue(_zip_extra_has_zip64(ntfs + b"\x01\x00"))
        self.assertTrue(_zip_extra_has_zip64(b"\x01\x00"))
        payload = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", b"window.a=1", 0, 10, 10, b"window.a=1"),
            ],
            extras={"a.js": ntfs + b"\x01\x00"},
        )
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(ZIP64_NEEDLE in item or "valid ZIP" in item for item in result["errors"]),
            result["errors"],
        )

    def test_honest_ntfs_extra_and_cd_zip64_regression(self):
        ntfs = struct.pack("<HH", 0x000a, 4) + b"ABCD"
        honest = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", b"window.a=1", 0, 10, 10, b"window.a=1"),
            ],
            extras={"a.js": ntfs},
        )
        self.assertTrue(_closed(honest)["ok"], _closed(honest))
        cd_zip64 = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", b"window.a=1", 0, 10, 10, b"window.a=1"),
            ],
            extras={"a.js": struct.pack("<HHQ", 0x0001, 8, 10)},
        )
        self.assertFalse(_closed(cd_zip64)["ok"])


class CbgSec130ReservedNfkcTests(unittest.TestCase):
    def test_nfkc_and_mn_reserved_components_are_rejected(self):
        names = (
            "＿preview_session/index.html",
            "_preview＿session/index.html",
            "_preview_session\u0301/index.html",
            "．git/index.html",
            ".ｇit/index.html",
            "ｓource.zip/index.html",
            "node＿modules/x.js",
            "ＣON.js",
            "ｃom1.js",
            "_préview_session/index.html",
            "%5fpreview_session/index.html",
            "．svn/index.html",
            "assets/_preview＿session/x.js",
        )
        for name in names:
            with self.subTest(name=repr(name)):
                files = [(name, HTML if name.endswith("index.html") else b"window.x=1")]
                if "index.html" not in name:
                    files.insert(0, ("index.html", HTML))
                result = _closed(_zip_bytes(files))
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(UNSAFE_NEEDLE in item for item in result["errors"]),
                    result["errors"],
                )
                self.assertIsNone(_safe_member(name if "/" in name else name))

    def test_ascii_reserved_still_rejected_and_substring_still_allowed(self):
        self.assertFalse(_closed(_zip_bytes([("_preview_session/index.html", HTML)]))["ok"])
        self.assertFalse(_closed(_zip_bytes([(".git/index.html", HTML)]))["ok"])
        self.assertFalse(
            _closed(_zip_bytes([("index.html", HTML), ("source.zip", b"PK\x03\x04xxxx")]))["ok"]
        )
        self.assertTrue(
            _closed(_zip_bytes([("index.html", HTML), ("_preview_session.js", b"window.x=1")]))["ok"]
        )
        self.assertTrue(
            _closed(_zip_bytes([("index.html", HTML), ("_preview-session/x.js", b"window.x=1")]))["ok"]
        )

    def test_nfkc_reserved_ban_is_not_vacuous(self):
        wrapper = "＿preview_session"
        self.assertIn("_preview_session", FORBIDDEN_ARCHIVE_PARTS)
        self.assertNotIn(wrapper.casefold(), FORBIDDEN_ARCHIVE_PARTS)
        self.assertNotEqual(wrapper.casefold(), "_preview_session")
        self.assertEqual(unicodedata.normalize("NFKC", wrapper).casefold(), "_preview_session")
        payload = _zip_bytes([(wrapper + "/index.html", HTML)])
        self.assertFalse(_closed(payload)["ok"])
        self.assertIsNone(_safe_member(wrapper + "/index.html"))
        con = "ＣON.js"
        self.assertNotEqual(con.split(".", 1)[0].casefold(), "con")
        self.assertEqual(unicodedata.normalize("NFKC", con).split(".", 1)[0].casefold(), "con")
        self.assertFalse(_closed(_zip_bytes([("index.html", HTML), (con, b"x=1")]))["ok"])


class CbgSec131MergeSlashTests(unittest.TestCase):
    def test_double_slash_zip_name_is_rejected(self):
        self.assertEqual(Path("foo//bar.js").parts, ("foo", "bar.js"))
        self.assertIsNone(_safe_member("foo//bar.js"))
        payload = _zip_bytes([("index.html", HTML), ("foo//bar.js", b"window.x=1")])
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any(UNSAFE_NEEDLE in item for item in result["errors"]), result["errors"])
        extracted, _wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_nfkc_whitespace_components_are_rejected(self):
        names = (
            "foo/\u00a0/bar.js",
            "foo/\u3000/bar.js",
            "foo/\u2003/bar.js",
            "foo/\u00a0bar.js",
        )
        for name in names:
            with self.subTest(name=repr(name)):
                part = name.split("/")[1] if "/" in name else name
                nfkc = unicodedata.normalize("NFKC", part)
                self.assertTrue(not nfkc.strip() or nfkc != part or "\u00a0" in name)
                result = _closed(_zip_bytes([("index.html", HTML), (name, b"window.x=1")]))
                self.assertFalse(result["ok"], result)
                self.assertIsNone(_safe_member(name))

    def test_merge_slashes_ban_is_not_vacuous(self):
        collapsed = Path("out").joinpath(*Path("foo//bar.js").parts)
        self.assertEqual(collapsed, Path("out/foo/bar.js"))
        self.assertNotEqual("foo//bar.js", "foo/bar.js")
        self.assertIn("", "foo//bar.js".split("/"))
        self.assertIsNone(_safe_member("foo//bar.js"))
        self.assertIsNotNone(_safe_member("foo/bar.js"))
        # Path.parts would map both names onto one extract target.
        self.assertEqual(
            Path("out").joinpath(*Path("foo//bar.js").parts),
            Path("out").joinpath(*Path("foo/bar.js").parts),
        )
        payload = _zip_bytes([("index.html", HTML), ("foo/bar.js", b"window.x=1")])
        self.assertTrue(_closed(payload)["ok"], _closed(payload))


class CbgSec132NfkcCollisionTests(unittest.TestCase):
    def test_fullwidth_and_ascii_names_collide(self):
        payload = _zip_bytes(
            [("index.html", HTML), ("a.js", b"window.A=1"), ("ａ.js", b"window.FULLWIDTH=1")]
        )
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any(DUPLICATE_NEEDLE in item for item in result["errors"]), result["errors"])
        extracted, _wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_ascii_casefold_collision_still_rejected(self):
        result = _closed(_zip_bytes([("index.html", HTML), ("a.js", b"x"), ("A.js", b"y")]))
        self.assertFalse(result["ok"], result)
        circled = _closed(_zip_bytes([("index.html", HTML), ("1.js", b"x"), ("①.js", b"y")]))
        self.assertFalse(circled["ok"], circled)
        nfc = _closed(
            _zip_bytes(
                [
                    ("index.html", HTML),
                    ("café.js", "café".encode("utf-8")),
                    ("cafe\u0301.js", b"y"),
                ]
            )
        )
        self.assertFalse(nfc["ok"], nfc)

    def test_nfkc_collision_ban_is_not_vacuous(self):
        fullwidth = "ａ.js"
        ascii_name = "a.js"
        self.assertNotEqual(
            unicodedata.normalize("NFC", fullwidth).casefold(),
            unicodedata.normalize("NFC", ascii_name).casefold(),
        )
        self.assertEqual(
            unicodedata.normalize("NFKC", fullwidth).casefold(),
            unicodedata.normalize("NFKC", ascii_name).casefold(),
        )
        payload = _zip_bytes(
            [("index.html", HTML), (ascii_name, b"window.A=1"), (fullwidth, b"window.B=1")]
        )
        self.assertFalse(_closed(payload)["ok"])
        honest = _closed(_zip_bytes([("index.html", HTML), (ascii_name, b"window.A=1")]))
        self.assertTrue(honest["ok"], honest)
        only_fullwidth = _closed(_zip_bytes([("index.html", HTML), (fullwidth, b"window.B=1")]))
        self.assertTrue(only_fullwidth["ok"], only_fullwidth)


class DepthMalformedAndHttpTests(unittest.TestCase):
    def test_malformed_round3_pocs_never_raise(self):
        samples = [
            _stored_unread_tail(),
            _stored_local_vs_cd_unread_tail(),
            _deflate_unread_tail(),
            _local_zip64_extra(sentinel=True),
            _zip_bytes([("＿preview_session/index.html", HTML)]),
            _zip_bytes([("index.html", HTML), ("foo//bar.js", b"x")]),
            _zip_bytes([("index.html", HTML), ("a.js", b"x"), ("ａ.js", b"y")]),
        ]
        for index, sample in enumerate(samples):
            with self.subTest(index=index):
                result = _closed(sample)
                self.assertFalse(result["ok"])
                self.assertIsInstance(result["errors"], list)
                self.assertTrue(result["errors"])


class MalformedZipHttpTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.environ.update({
            "STORAGE_ROOT": self._tmp.name,
            "DATABASE_PATH": str(Path(self._tmp.name) / "r3a.sqlite3"),
            "DATABASE_URL": "",
            "SECRET_KEY": "security-gauntlet-secret-key-32chars!!",
            "CBG_DEV": "1",
            "CBG_SKIP_DOTENV": "1",
            "MAIL_ENABLED": "0",
            "ADMIN_BOOTSTRAP_USERNAME": "",
            "ADMIN_BOOTSTRAP_EMAIL": "",
            "ADMIN_BOOTSTRAP_PASSWORD": "",
            "SESSION_COOKIE_SECURE": "0",
            "RATE_WINDOW_SECONDS": "900",
            "RATE_LOGIN_PER_IP": "100",
            "RATE_REGISTER_PER_IP": "100",
        })
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        from app import create_app
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        self.app = create_app()
        self.client = self.app.test_client()
        now = iso()
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    "r3auser",
                    "r3auser@example.com",
                    hash_password("SecurePass!23"),
                    "r3auser",
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            self.licence_id = fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]
        login = self._post("/login", {"login": "r3auser", "password": "SecurePass!23"})
        login.close()

    def tearDown(self):
        self._tmp.cleanup()

    def _csrf(self):
        response = self.client.get("/")
        response.close()
        with self.client.session_transaction() as session:
            return session["_csrf"]

    def _post(self, path, data=None, **kwargs):
        payload = dict(data or {})
        payload["csrf_token"] = self._csrf()
        return self.client.post(path, data=payload, **kwargs)

    def _upload_zip(self, payload, filename="game.zip"):
        return self._post(
            "/dashboard/games/new",
            {
                "title": "R3A Zip Probe",
                "ingest_path": "static_zip",
                "licence_id": str(self.licence_id),
                "action": "draft",
                "package": (io.BytesIO(payload), filename),
            },
            content_type="multipart/form-data",
        )

    def test_round3_pocs_are_200_with_errors_not_500(self):
        samples = {
            "stored-slack": _stored_unread_tail(),
            "local-cd-lie": _stored_local_vs_cd_unread_tail(),
            "deflate-slack": _deflate_unread_tail(),
            "local-zip64": _local_zip64_extra(sentinel=True),
            "nfkc-preview": _zip_bytes([("＿preview_session/index.html", HTML)]),
            "merge-slash": _zip_bytes([("index.html", HTML), ("foo//bar.js", b"x")]),
            "nfkc-collision": _zip_bytes([("index.html", HTML), ("a.js", b"x"), ("ａ.js", b"y")]),
        }
        for label, payload in samples.items():
            with self.subTest(label=label):
                response = self._upload_zip(payload)
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200, body[:240])
                self.assertNotIn("Traceback", body)
                self.assertNotIn("zlib.error", body)
                self.assertNotIn("BadZipFile", body)
                self.assertNotIn("SECRET_KEY", body)
                self.assertIn("error-list", body)
                response.close()

    def test_honest_zip_still_saves(self):
        response = self._upload_zip(_zip_bytes([("index.html", HTML)]))
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:240])
        response.close()


if __name__ == "__main__":
    unittest.main()
