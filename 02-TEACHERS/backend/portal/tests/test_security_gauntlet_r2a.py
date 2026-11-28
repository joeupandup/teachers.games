"""Wave-2 round-2 Lane A: archive ingest (CBG-SEC-068–072).

Crafted archives must not write outside storage/games/<public_id>/vN/, hide a
payload the validator never inspected, exhaust resources, or return an
unhandled 500. Names are not HTML-unescaped or percent-decoded into separators.
"""
from __future__ import annotations

import inspect
import io
import os
import struct
import sys
import tempfile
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
    MAX_ARCHIVE_PATH_DEPTH,
    extract_zip_to,
    validate_zip_bytes,
)
from tests.test_security_gauntlet_w2a_archive import (  # noqa: E402
    HTML,
    _closed,
    _find_eocd,
    _inject_zip64_records,
    _oversize_stored_member,
    _patch_member_method,
    _zip_bytes,
)


SIZE_MISMATCH_NEEDLE = "size metadata"
ZIP64_NEEDLE = "ZIP64"
UNSAFE_NEEDLE = "Unsafe or forbidden path"


def _pack_members(entries):
    """Build a STORED/DEFLATE ZIP from (name, payload, method, csize, fsize, crc_src)."""
    parts = bytearray()
    recs = []
    for name, payload, method, csize, fsize, crc_src in entries:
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
                0,
            )
        )
        parts.extend(name_b)
        parts.extend(payload)
        recs.append((offset, name_b, crc, csize, fsize, method))
    cd_start = len(parts)
    cd_blob = b""
    for offset, name_b, crc, csize, fsize, method in recs:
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


def _stored_prefix_lie(tail=b"HIDDEN_TAIL_NOT_INSPECTED"):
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


def _member_zip64_sentinel():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("index.html", HTML)
        info = zipfile.ZipInfo("a.js")
        info.extra = struct.pack("<HHQ", 0x0001, 8, 11)
        archive.writestr(info, b"window.a=1")
    payload = bytearray(buffer.getvalue())
    eocd = payload.rfind(b"PK\x05\x06")
    _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", payload, eocd + 4)
    pos = off
    while pos < off + csz:
        fnlen, extra, comment = struct.unpack_from("<HHH", payload, pos + 28)
        name = bytes(payload[pos + 46:pos + 46 + fnlen]).decode("utf-8")
        if name == "a.js":
            struct.pack_into("<L", payload, pos + 24, 0xFFFFFFFF)
            break
        pos += 46 + fnlen + extra + comment
    return bytes(payload)


def _extract_stays_inside(payload):
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "out"
        try:
            extract_zip_to(payload, dest)
        except ValueError:
            wrote = list(dest.rglob("*")) if dest.exists() else []
            return False, wrote, False
        escaped = False
        if dest.exists():
            resolved = dest.resolve()
            for found in dest.rglob("*"):
                if found.is_file():
                    found.resolve().relative_to(resolved)
        leaked = (Path(tmp) / "escape.js").exists() or (Path(tmp) / "escape.html").exists()
        return True, list(dest.rglob("*")) if dest.exists() else [], leaked


class CbgSec068SizeLieTests(unittest.TestCase):
    def test_stored_claimed_size_hides_uninspected_tail(self):
        payload = _stored_prefix_lie()
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(
                SIZE_MISMATCH_NEEDLE in item.lower() or "read safely" in item.lower()
                for item in result["errors"]
            ),
            result["errors"],
        )
        extracted, wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)
        self.assertFalse(any(path.suffix == ".js" and path.is_file() for path in wrote))

    def test_deflate_claimed_size_hides_rejected_network_js(self):
        payload = _deflate_prefix_lie()
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(
                SIZE_MISMATCH_NEEDLE in item.lower() or "read safely" in item.lower()
                for item in result["errors"]
            ),
            result["errors"],
        )
        extracted, _wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_size_lie_product_has_both_reader_and_stored_equality(self):
        from app.services import game_validate as gv

        reader = inspect.getsource(gv._read_inspected_member)
        self.assertIn("file_size + 1", reader)
        self.assertIn("_compress_left", reader)
        validate = inspect.getsource(gv.validate_zip_bytes)
        self.assertIn("compress_size != info.file_size", validate)
        extract = inspect.getsource(gv.extract_zip_to)
        self.assertIn("_read_inspected_member", extract)

    def test_honest_stored_and_deflate_still_match_claimed_size(self):
        stored = _closed(_zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]))
        self.assertTrue(stored["ok"], stored)
        deflated = _closed(
            _zip_bytes(
                [("index.html", HTML), ("a.js", b"window.a=1")],
                compression=zipfile.ZIP_DEFLATED,
            )
        )
        self.assertTrue(deflated["ok"], deflated)

    def test_stored_size_lie_mutation_crc_of_full_payload_still_fails(self):
        prefix = b"window.SAFE=1;"
        full = prefix + b"TAIL"
        payload = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", full, 0, len(full), len(prefix), full),
            ]
        )
        result = _closed(payload)
        self.assertFalse(result["ok"], result)


class CbgSec069MemberZip64Tests(unittest.TestCase):
    def test_member_zip64_extra_with_size_sentinel_is_rejected(self):
        payload = _member_zip64_sentinel()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            info = archive.getinfo("a.js")
            self.assertEqual(info.file_size, 11)
            self.assertIn(b"\x01\x00", info.extra[:2])
        result = _closed(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(
            any(ZIP64_NEEDLE in item or SIZE_MISMATCH_NEEDLE in item.lower() for item in result["errors"]),
            result["errors"],
        )

    def test_zip64_extra_without_sentinel_is_still_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            info = zipfile.ZipInfo("a.js")
            info.extra = struct.pack("<HHQQ", 0x0001, 16, 10, 10)
            archive.writestr(info, b"window.a=1")
        result = _closed(buffer.getvalue())
        self.assertFalse(result["ok"], result)
        self.assertTrue(any(ZIP64_NEEDLE in item for item in result["errors"]), result["errors"])

    def test_classic_zip64_gap_still_rejected(self):
        injected = _inject_zip64_records(_zip_bytes([("index.html", HTML)]))
        result = _closed(injected)
        self.assertFalse(result["ok"], result)


class CbgSec070PreviewSessionNameTests(unittest.TestCase):
    def test_preview_session_wrapper_and_nested_component_are_rejected(self):
        names = (
            "_preview_session/index.html",
            "_PREVIEW_SESSION/index.html",
            "_Preview_Session/index.html",
            "index.html",
        )
        for wrapper in names[:3]:
            with self.subTest(name=wrapper):
                result = _closed(_zip_bytes([(wrapper, HTML)]))
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(UNSAFE_NEEDLE in item for item in result["errors"]),
                    result["errors"],
                )
        nested = _closed(_zip_bytes([
            ("index.html", HTML),
            ("_preview_session/game.js", b"window.x=1"),
        ]))
        self.assertFalse(nested["ok"], nested)
        deep = _closed(_zip_bytes([
            ("index.html", HTML),
            ("assets/_preview_session/game.js", b"window.x=1"),
        ]))
        self.assertFalse(deep["ok"], deep)

    def test_preview_session_ban_is_exact_not_substring(self):
        allowed = _closed(_zip_bytes([
            ("index.html", HTML),
            ("_preview_session.js", b"window.x=1"),
        ]))
        self.assertTrue(allowed["ok"], allowed)
        hyphen = _closed(_zip_bytes([
            ("index.html", HTML),
            ("_preview-session/x.js", b"window.x=1"),
        ]))
        self.assertTrue(hyphen["ok"], hyphen)
        doubled = _closed(_zip_bytes([
            ("index.html", HTML),
            ("__preview_session/x.js", b"window.x=1"),
        ]))
        self.assertTrue(doubled["ok"], doubled)

    def test_preview_session_ban_is_not_vacuous(self):
        self.assertIn("_preview_session", FORBIDDEN_ARCHIVE_PARTS)
        from app.services import game_validate as gv

        payload = _zip_bytes([("_preview_session/index.html", HTML)])
        self.assertFalse(_closed(payload)["ok"])
        original = set(gv.FORBIDDEN_ARCHIVE_PARTS)
        try:
            gv.FORBIDDEN_ARCHIVE_PARTS.discard("_preview_session")
            result = gv.validate_zip_bytes(payload)
            forbidden = any(
                "unsafe or forbidden path" in item.lower()
                for item in result.get("errors") or []
            )
            self.assertFalse(
                forbidden,
                "removing _preview_session from FORBIDDEN_ARCHIVE_PARTS must not "
                f"still reject the name: {result}",
            )
        finally:
            gv.FORBIDDEN_ARCHIVE_PARTS.clear()
            gv.FORBIDDEN_ARCHIVE_PARTS.update(original)


class CbgSec071UnicodeParentTests(unittest.TestCase):
    def test_cf_prefixed_dotdot_is_rejected(self):
        names = (
            "..\u200b/escape.js",
            "..\u202c/escape.js",
            "..\u202a/escape.js",
            "..\u2060/escape.js",
            "..\ufeff/escape.js",
            "foo/..\u200b/bar.js",
            "icon\u202ejsp.exe.js",
            "..\u0301/escape.js",
            ".\u0301./escape.js",
        )
        for name in names:
            with self.subTest(name=repr(name)):
                result = _closed(_zip_bytes([("index.html", HTML), (name, b"x=1")]))
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(UNSAFE_NEEDLE in item for item in result["errors"]),
                    result["errors"],
                )
                extracted, _wrote, leaked = _extract_stays_inside(
                    _zip_bytes([("index.html", HTML), (name, b"x=1")])
                )
                self.assertFalse(extracted)
                self.assertFalse(leaked)

    def test_nfkc_fullwidth_slash_is_not_a_separator_escape_and_is_rejected(self):
        # ASCII slash after fullwidth is already rejected (component ends with '.').
        mixed = "foo\uff0f../escape.js"
        self.assertFalse(_closed(_zip_bytes([("index.html", HTML), (mixed, b"x=1")]))["ok"])
        # Compatibility slash only: NFKC(U+FF0F) is '/', which must not become a
        # path separator after a later normalize.
        name = "foo\uff0f..\uff0fescape.js"
        result = _closed(_zip_bytes([("index.html", HTML), (name, b"x=1")]))
        self.assertFalse(result["ok"], result)
        extracted, _wrote, leaked = _extract_stays_inside(
            _zip_bytes([("index.html", HTML), (name, b"x=1")])
        )
        self.assertFalse(extracted)
        self.assertFalse(leaked)

    def test_ascii_dotdot_still_rejected(self):
        result = _closed(_zip_bytes([("index.html", HTML), ("foo/../escape.js", b"x")]))
        self.assertFalse(result["ok"], result)


class CbgSec072EncodedNameTests(unittest.TestCase):
    def test_entity_and_percent_parent_names_are_rejected(self):
        names = (
            "..&#47;escape.js",
            "..&sol;escape.js",
            "..&#x2f;escape.js",
            "%2e%2e/%2e%2e/escape.js",
            "%2e%2e%2fescape.js",
            "%2e%2e/escape.js",
            "%252e%252e/escape.js",
            "%2E%2E/escape.js",
            "..&#00047;escape.js",
            "foo/%2e%2e/x.js",
        )
        for name in names:
            with self.subTest(name=name):
                payload = _zip_bytes([("index.html", HTML), (name, b"x=1")])
                result = _closed(payload)
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(UNSAFE_NEEDLE in item for item in result["errors"]),
                    result["errors"],
                )
                extracted, _wrote, leaked = _extract_stays_inside(payload)
                self.assertFalse(extracted)
                self.assertFalse(leaked)

    def test_utf7_filename_is_not_decoded_into_dotdot(self):
        # "+AC4ALgAv-escape.js" is UTF-7 for "../escape.js". Portal zipfile
        # names are cp437/utf-8, not UTF-7. Keep the literal or reject; never
        # write ../escape.js.
        payload = _zip_bytes([("index.html", HTML), ("+AC4ALgAv-escape.js", b"x")])
        result = _closed(payload)
        extracted, wrote, leaked = _extract_stays_inside(payload)
        self.assertFalse(leaked)
        file_names = [path.name for path in wrote]
        self.assertNotIn("escape.js", file_names)
        if result["ok"]:
            self.assertTrue(extracted)
            self.assertIn("+AC4ALgAv-escape.js", file_names)
        else:
            self.assertFalse(extracted)

    def test_playable_index_html_is_exact_not_substring(self):
        rejected = (
            [("notindex.html", HTML)],
            [("myindex.html", HTML)],
            [("fooindex.html", HTML)],
            [("index.htm", HTML)],
            [("index.html-extra.html", HTML)],
            [("dist/notindex.html", HTML), ("dist/app.js", b"x=1")],
        )
        for files in rejected:
            with self.subTest(files=[name for name, _content in files]):
                result = _closed(_zip_bytes(files))
                self.assertFalse(result["ok"], result)
        self.assertTrue(_closed(_zip_bytes([("INDEX.HTML", HTML)]))["ok"])
        extra = _closed(_zip_bytes([("index.html", HTML), ("page.html", HTML)]))
        self.assertTrue(extra['ok'], extra)
        self.assertEqual(extra['playable_entry'], 'index.html')
        self.assertTrue(_closed(_zip_bytes([("dist/index.html", HTML), ("dist/a.js", b"x")]))["ok"])
        self.assertFalse(
            _closed(_zip_bytes([("index.html", HTML), ("source.zip", b"PK\x03\x04xxxx")]))["ok"]
        )
        self.assertTrue(
            _closed(_zip_bytes([("index.html", HTML), ("source.zip.js", b"window.x=1")]))["ok"]
        )


class DepthAndMalformedHttpTests(unittest.TestCase):
    def test_depth_cap_23_24_25(self):
        self.assertEqual(MAX_ARCHIVE_PATH_DEPTH, 24)

        def path_with_n_parts(count):
            return "/".join(["d"] * (count - 1) + ["x.js"])

        for depth, should_accept in ((23, True), (24, True), (25, False)):
            with self.subTest(depth=depth):
                name = path_with_n_parts(depth)
                self.assertEqual(len(name.split("/")), depth)
                result = _closed(_zip_bytes([("index.html", HTML), (name, b"x")]))
                if should_accept:
                    self.assertTrue(result["ok"], result)
                else:
                    self.assertFalse(result["ok"], result)

    def test_local_only_bzip2_method_does_not_hide_bytes(self):
        payload = bytearray(_zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]))
        eocd = _find_eocd(payload)
        _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", payload, eocd + 4)
        pos = off
        while pos < off + csz:
            fnlen, extra, comment = struct.unpack_from("<HHH", payload, pos + 28)
            name = bytes(payload[pos + 46:pos + 46 + fnlen]).decode("utf-8")
            if name == "a.js":
                local_offset = struct.unpack_from("<L", payload, pos + 42)[0]
                struct.pack_into("<H", payload, local_offset + 8, zipfile.ZIP_BZIP2)
                break
            pos += 46 + fnlen + extra + comment
        raw = bytes(payload)
        result = _closed(raw)
        if result["ok"]:
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "out"
                extract_zip_to(raw, dest)
                self.assertEqual((dest / "a.js").read_bytes(), b"window.a=1")
        else:
            self.assertTrue(result["errors"])

    def test_malformed_archives_never_raise_and_are_not_ok(self):
        samples = [
            b"",
            b"not a zip",
            b"PK\x03\x04truncated",
            b"PK\x05\x06" + b"\x00" * 18,
            _oversize_stored_member(),
            _inject_zip64_records(_zip_bytes([("index.html", HTML)])),
            _patch_member_method(_zip_bytes([("index.html", HTML), ("a.js", b"xxxx")]), "a.js", 8),
            _stored_prefix_lie(),
            _deflate_prefix_lie(),
            _member_zip64_sentinel(),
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
            "DATABASE_PATH": str(Path(self._tmp.name) / "r2a.sqlite3"),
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
                    "r2auser",
                    "r2auser@example.com",
                    hash_password("SecurePass!23"),
                    "r2auser",
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            self.licence_id = fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]
        login = self._post("/login", {"login": "r2auser", "password": "SecurePass!23"})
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
                "title": "R2A Zip Probe",
                "ingest_path": "static_zip",
                "licence_id": str(self.licence_id),
                "action": "draft",
                "package": (io.BytesIO(payload), filename),
            },
            content_type="multipart/form-data",
        )

    def test_malformed_zip_is_200_with_errors_not_500(self):
        samples = {
            "empty": b"",
            "notzip": b"not a zip",
            "trunc": b"PK\x03\x04truncated",
            "eocd": b"PK\x05\x06" + b"\x00" * 18,
            "oversize": _oversize_stored_member(),
            "zip64": _inject_zip64_records(_zip_bytes([("index.html", HTML)])),
            "deflate": _patch_member_method(
                _zip_bytes([("index.html", HTML), ("a.js", b"xxxx")]), "a.js", 8
            ),
            "stored-lie": _stored_prefix_lie(),
            "deflate-lie": _deflate_prefix_lie(),
            "zip64-member": _member_zip64_sentinel(),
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
