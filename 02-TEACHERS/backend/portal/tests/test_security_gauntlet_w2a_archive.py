"""Wave-2 Lane A: archive ingest gauntlet for Portal v3.2.

Crafted archives must not write outside storage/games/<public_id>/vN/, exhaust
resources, raise an unhandled 500, or reach extract with bytes the validator
did not inspect. Tests are bounded synthetics — they do not build real zip
bombs.
"""
from __future__ import annotations

import io
import os
import stat
import struct
import sys
import tempfile
import threading
import unicodedata
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

from app.services.game_validate import (  # noqa: E402
    MAX_ARCHIVE_PATH_DEPTH,
    _zip_directory_preflight,
    extract_zip_to,
    validate_zip_bytes,
)
from app import config  # noqa: E402


def _bind_storage(path):
    """Point every config alias at *path* after other tests reloaded app.*."""
    from app.routes import dashboard
    from app import storage_paths

    target = Path(path)
    originals = (config.STORAGE, storage_paths.config.STORAGE, dashboard.config.STORAGE)
    config.STORAGE = target
    storage_paths.config.STORAGE = target
    dashboard.config.STORAGE = target
    return originals


def _restore_storage(originals):
    from app.routes import dashboard
    from app import storage_paths

    config.STORAGE, storage_paths.config.STORAGE, dashboard.config.STORAGE = originals


HTML = b"<!doctype html><html><body>Play</body></html>"
ALLOWED_ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


def _zip_bytes(files, compression=zipfile.ZIP_STORED):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=compression) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


def _find_eocd(data: bytes) -> int:
    search_start = max(0, len(data) - (22 + 65_535))
    offset = data.rfind(b"PK\x05\x06", search_start)
    if offset < 0:
        raise AssertionError("test fixture is missing EOCD")
    return offset


def _inject_zip64_records(data: bytes) -> bytes:
    """Insert ZIP64 EOCD+locator in the CD–EOCD gap; classic EOCD stays non-sentinel."""
    eocd = _find_eocd(data)
    _sig, disk, cdisk, de, tot, csz, off, com = struct.unpack_from("<4s4H2LH", data, eocd)
    zip64_eocd = struct.pack(
        "<4sQHHLLQQQQ",
        b"PK\x06\x06",
        44,
        45,
        45,
        0,
        0,
        tot,
        tot,
        csz,
        off,
    )
    zip64_locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, eocd, 1)
    return data[:eocd] + zip64_eocd + zip64_locator + data[eocd:]


def _insert_gap_before_eocd(data: bytes, gap: bytes) -> bytes:
    eocd = _find_eocd(data)
    return data[:eocd] + gap + data[eocd:]


def _patch_member_method(data: bytes, member: str, method: int) -> bytes:
    patched = bytearray(data)
    eocd = _find_eocd(patched)
    _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", patched, eocd + 4)
    cd = bytearray(patched[off:off + csz])
    pos = 0
    while pos < len(cd):
        fnlen, extra, comment = struct.unpack_from("<HHH", cd, pos + 28)
        name = bytes(cd[pos + 46:pos + 46 + fnlen]).decode("utf-8")
        if name == member:
            struct.pack_into("<H", cd, pos + 10, method)
            patched[off:off + csz] = cd
            local_offset = struct.unpack_from("<L", cd, pos + 42)[0]
            struct.pack_into("<H", patched, local_offset + 8, method)
            return bytes(patched)
        pos += 46 + fnlen + extra + comment
    raise AssertionError(f"member {member!r} not found")


def _oversize_stored_member() -> bytes:
    """STORED a.js claims 5000 bytes; only 4 payload bytes follow the local header."""
    parts = bytearray()

    def add(name: str, data: bytes, csize=None, fsize=None):
        name_b = name.encode("utf-8")
        payload = data
        crc = zlib.crc32(data) & 0xFFFFFFFF
        csize = len(payload) if csize is None else csize
        fsize = len(data) if fsize is None else fsize
        offset = len(parts)
        parts.extend(
            struct.pack(
                "<4s2B4HL2L2H",
                b"PK\x03\x04",
                20,
                0,
                0,
                0,
                0,
                0,
                crc,
                len(payload),
                fsize,
                len(name_b),
                0,
            )
        )
        parts.extend(name_b)
        parts.extend(payload)
        return offset, name_b, crc, csize, fsize

    off1, n1, crc1, cs1, fs1 = add("index.html", HTML)
    off2, n2, crc2, cs2, fs2 = add("a.js", b"abcd", csize=5000, fsize=5000)
    cd_start = len(parts)

    def cd(offset, name_b, crc, csize, fsize):
        rec = struct.pack(
            "<4s4B4HL2L5H2L",
            b"PK\x01\x02",
            20,
            3,
            20,
            0,
            0,
            0,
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
        return rec + name_b

    cd_blob = cd(off1, n1, crc1, cs1, fs1) + cd(off2, n2, crc2, cs2, fs2)
    parts.extend(cd_blob)
    parts.extend(struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 2, 2, len(cd_blob), cd_start, 0))
    return bytes(parts)


def _closed(payload):
    """validate_zip_bytes must fail closed and never raise."""
    try:
        result = validate_zip_bytes(payload)
    except Exception as exc:  # pragma: no cover - the assertion is the test
        raise AssertionError(f"validate_zip_bytes raised {type(exc).__name__}: {exc}") from exc
    return result


class ArchiveIngestGauntletTests(unittest.TestCase):
    def test_depth_cap_at_23_24_25(self):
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
                    self.assertTrue(
                        any("Unsafe or forbidden path" in item for item in result["errors"])
                    )

    def test_invalid_deflate_does_not_raise(self):
        payload = _patch_member_method(
            _zip_bytes([("index.html", HTML), ("a.js", b"not-deflate-data-xxxx")]),
            "a.js",
            zipfile.ZIP_DEFLATED,
        )
        result = _closed(payload)
        self.assertFalse(result["ok"])
        self.assertTrue(result["errors"])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                extract_zip_to(payload, Path(tmp) / "out")
            self.assertFalse((Path(tmp) / "out").exists() and any((Path(tmp) / "out").rglob("*")))

    def test_oversize_stored_member_does_not_raise_eof(self):
        payload = _oversize_stored_member()
        result = _closed(payload)
        self.assertFalse(result["ok"])
        self.assertTrue(result["errors"])

    def test_zip64_gap_records_are_rejected(self):
        honest = _zip_bytes([("index.html", HTML), ("game.js", b"window.ok=1")])
        injected = _inject_zip64_records(honest)
        self.assertIsNone(_zip_directory_preflight(honest))
        preflight = _zip_directory_preflight(injected)
        self.assertIsNotNone(preflight)
        # Gap rejection alone is not the ZIP64 control. A locator/EOCD overlay
        # must be named as ZIP64 so deleting those signature checks goes red.
        self.assertIn("ZIP64", preflight)
        result = _closed(injected)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("ZIP64" in item for item in result["errors"]), result)
        python_names = zipfile.ZipFile(io.BytesIO(injected)).namelist()
        self.assertEqual(python_names, ["index.html", "game.js"])

    def test_cd_eocd_gap_padding_is_rejected(self):
        honest = _zip_bytes([("index.html", HTML)])
        gapped = _insert_gap_before_eocd(honest, b"\x00" * 8)
        self.assertIsNotNone(_zip_directory_preflight(gapped))
        self.assertFalse(_closed(gapped)["ok"])

    def test_zip64_locator_only_gap_is_rejected(self):
        honest = _zip_bytes([("index.html", HTML)])
        eocd = _find_eocd(honest)
        locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, 0, 1)
        injected = honest[:eocd] + locator + honest[eocd:]
        preflight = _zip_directory_preflight(injected)
        self.assertIsNotNone(preflight)
        self.assertIn("ZIP64", preflight)
        result = _closed(injected)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("ZIP64" in item for item in result["errors"]), result)

    def test_zip64_eocd_sentinels_are_rejected(self):
        honest = _zip_bytes([("index.html", HTML)])
        eocd = _find_eocd(honest)
        patched = bytearray(honest)
        struct.pack_into("<HH", patched, eocd + 8, 0xFFFF, 0xFFFF)
        self.assertEqual(
            _zip_directory_preflight(bytes(patched)),
            "ZIP64 archives are not supported for browser-ready games.",
        )

    def test_bzip2_and_lzma_are_rejected(self):
        for compression, label in (
            (zipfile.ZIP_BZIP2, "bzip2"),
            (zipfile.ZIP_LZMA, "lzma"),
        ):
            with self.subTest(label=label):
                payload = _zip_bytes(
                    [("index.html", HTML), ("a.js", b"window.a=1")],
                    compression=compression,
                )
                result = _closed(payload)
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any("compression" in item.lower() for item in result["errors"]),
                    result["errors"],
                )

    def test_unknown_compression_method_is_rejected(self):
        for method in (9, 6, 1, 99):
            with self.subTest(method=method):
                payload = _patch_member_method(
                    _zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]),
                    "a.js",
                    method,
                )
                result = _closed(payload)
                self.assertFalse(result["ok"])
                self.assertTrue(any("compression" in item.lower() for item in result["errors"]))

    def test_directory_entry_with_payload_is_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            archive.writestr(zipfile.ZipInfo("assets/"), b"hidden-bytes")
        result = _closed(buffer.getvalue())
        self.assertFalse(result["ok"])
        self.assertTrue(any("directory" in item.lower() for item in result["errors"]))

    def test_empty_directory_entry_is_still_allowed(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            archive.writestr("assets/ok.js", b"window.ok=1")
            archive.writestr(zipfile.ZipInfo("assets/"), b"")
        result = _closed(buffer.getvalue())
        self.assertTrue(result["ok"], result)

    def test_symlink_and_hardlink_metadata_do_not_escape(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", HTML)
            link = zipfile.ZipInfo("linked.js")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, b"../escape.js")
            unix_extra = struct.pack("<HH", 0x000D, 16) + (b"\x00" * 12) + b"/etc"
            regular = zipfile.ZipInfo("meta.js")
            regular.create_system = 3
            regular.external_attr = 0o100644 << 16
            regular.extra = unix_extra
            archive.writestr(regular, b"window.x=1")
        payload = buffer.getvalue()
        result = _closed(payload)
        self.assertFalse(result["ok"])
        self.assertTrue(any("Symbolic links" in item for item in result["errors"]))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            with self.assertRaises(ValueError):
                extract_zip_to(payload, dest)

    def test_nfc_nfd_collisions_are_rejected(self):
        nfc = unicodedata.normalize("NFC", "café.js")
        nfd = unicodedata.normalize("NFD", "café.js")
        self.assertNotEqual(nfc, nfd)
        result = _closed(_zip_bytes([
            ("index.html", HTML),
            (nfc, b"a=1"),
            (nfd, b"b=2"),
        ]))
        self.assertFalse(result["ok"])
        self.assertTrue(any("Duplicate" in item for item in result["errors"]))

    def test_windows_device_names_and_backslash(self):
        rejected = (
            "CON.js",
            "aux.html",
            "nul.txt",
            "com1.css",
            "lpt9.png",
            "assets/COM1/x.js",
            r"assets\ok.js",
            "C:/Windows/system.ini",
        )
        for name in rejected:
            with self.subTest(name=name):
                self.assertFalse(
                    _closed(_zip_bytes([("index.html", HTML), (name, b"x")]))["ok"]
                )

    def test_overlong_paths_and_components(self):
        self.assertFalse(
            _closed(_zip_bytes([("index.html", HTML), ("a" * 256 + ".js", b"x")]))["ok"]
        )
        self.assertFalse(
            _closed(_zip_bytes([
                ("index.html", HTML),
                ("assets/" + ("a" * 256) + ".js", b"x"),
            ]))["ok"]
        )

    def test_zero_byte_member_is_accepted_when_otherwise_safe(self):
        result = _closed(_zip_bytes([("index.html", HTML), ("empty.js", b"")]))
        self.assertTrue(result["ok"], result)
        self.assertIn("empty.js", result["files"])

    def test_polyglot_member_and_prefixed_archive(self):
        inner = _zip_bytes([("hidden.txt", b"secret")])
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16 + inner
        member = _closed(_zip_bytes([("index.html", HTML), ("assets/pic.png", png)]))
        self.assertFalse(member["ok"])
        self.assertTrue(any("nested" in item.lower() for item in member["errors"]))

        prefixed = b"GIF89a" + b"\x00" * 8 + _zip_bytes([("index.html", HTML)])
        outer = _closed(prefixed)
        self.assertFalse(outer["ok"], outer)

    def test_nested_zip_and_ratio_bomb_are_rejected(self):
        nested = _closed(_zip_bytes([
            ("index.html", HTML),
            ("payload.js", _zip_bytes([("x.txt", b"y")])),
        ]))
        self.assertFalse(nested["ok"])
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.html", "A" * 200_000)
        ratio = _closed(bomb.getvalue())
        self.assertFalse(ratio["ok"])
        self.assertTrue(any("compression ratio" in item.lower() for item in ratio["errors"]))

    def test_encrypted_flag_patched_after_write_is_rejected(self):
        payload = bytearray(_zip_bytes([("index.html", HTML), ("secret.js", b"window.x=1")]))
        eocd = _find_eocd(payload)
        _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", payload, eocd + 4)
        cd = bytearray(payload[off:off + csz])
        pos = 0
        while pos < len(cd):
            fnlen, extra, comment = struct.unpack_from("<HHH", cd, pos + 28)
            name = bytes(cd[pos + 46:pos + 46 + fnlen]).decode("utf-8")
            if name == "secret.js":
                flags = struct.unpack_from("<H", cd, pos + 8)[0]
                struct.pack_into("<H", cd, pos + 8, flags | 0x1)
                payload[off:off + csz] = cd
                local_offset = struct.unpack_from("<L", cd, pos + 42)[0]
                struct.pack_into("<H", payload, local_offset + 6, flags | 0x1)
                break
            pos += 46 + fnlen + extra + comment
        result = _closed(bytes(payload))
        self.assertFalse(result["ok"])
        self.assertTrue(any("encrypted" in item.lower() for item in result["errors"]))

    def test_local_only_encrypt_flag_does_not_change_extracted_bytes(self):
        payload = bytearray(_zip_bytes([("index.html", HTML), ("a.js", b"window.a=1")]))
        eocd = _find_eocd(payload)
        _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", payload, eocd + 4)
        cd = payload[off:off + csz]
        pos = 0
        while pos < len(cd):
            fnlen, extra, comment = struct.unpack_from("<HHH", cd, pos + 28)
            name = bytes(cd[pos + 46:pos + 46 + fnlen]).decode("utf-8")
            if name == "a.js":
                local_offset = struct.unpack_from("<L", cd, pos + 42)[0]
                flags = struct.unpack_from("<H", payload, local_offset + 6)[0]
                struct.pack_into("<H", payload, local_offset + 6, flags | 0x1)
                break
            pos += 46 + fnlen + extra + comment
        result = _closed(bytes(payload))
        if result["ok"]:
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "out"
                extract_zip_to(bytes(payload), dest)
                self.assertEqual((dest / "a.js").read_bytes(), b"window.a=1")
                self.assertFalse((dest / "a.js").is_symlink())
        else:
            self.assertFalse(result["ok"])

    def test_local_central_filename_mismatch_fail_closed(self):
        payload = bytearray(_zip_bytes([("index.html", HTML), ("ok.js", b"x=1")]))
        eocd = _find_eocd(payload)
        _disk, _cdisk, _de, _tot, csz, off, _com = struct.unpack_from("<4H2LH", payload, eocd + 4)
        cd = payload[off:off + csz]
        pos = 0
        while pos < len(cd):
            fnlen, extra, comment = struct.unpack_from("<HHH", cd, pos + 28)
            name = bytes(cd[pos + 46:pos + 46 + fnlen]).decode("utf-8")
            if name == "ok.js":
                local_offset = struct.unpack_from("<L", cd, pos + 42)[0]
                local_name = payload[local_offset + 30:local_offset + 30 + fnlen]
                self.assertEqual(local_name, b"ok.js")
                payload[local_offset + 30:local_offset + 30 + fnlen] = b"no.js"
                break
            pos += 46 + fnlen + extra + comment
        result = _closed(bytes(payload))
        self.assertFalse(result["ok"])

    def test_extract_revalidates_and_does_not_write_on_failure(self):
        payload = _zip_bytes([("index.html", HTML), ("../escape.js", b"x")])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            with self.assertRaises(ValueError):
                extract_zip_to(payload, dest)
            self.assertFalse(dest.exists() and any(dest.rglob("*")))
            self.assertFalse((Path(tmp) / "escape.js").exists())

    def test_file_count_and_expanded_size_still_enforced(self):
        too_many = mock.Mock()
        too_many.infolist.return_value = [
            mock.Mock(
                filename=f"f-{index}.txt",
                file_size=1,
                compress_size=1,
                external_attr=0,
                flag_bits=0,
                compress_type=zipfile.ZIP_STORED,
                is_dir=lambda: False,
            )
            for index in range(config.MAX_EXTRACTED_GAME_FILES + 1)
        ]
        with mock.patch("app.services.game_validate.zipfile.ZipFile", return_value=too_many):
            result = _closed(b"synthetic-test-archive")
        self.assertFalse(result["ok"])
        self.assertIn("Archive contains too many files.", result["errors"])

    def test_malformed_inputs_never_raise(self):
        samples = [
            b"",
            b"not a zip",
            b"PK\x03\x04truncated",
            b"PK\x05\x06" + b"\x00" * 18,
            _zip_bytes([]),
            b"GIF89a" + _zip_bytes([("index.html", HTML)]),
            _oversize_stored_member(),
            _inject_zip64_records(_zip_bytes([("index.html", HTML)])),
            _patch_member_method(_zip_bytes([("index.html", HTML), ("a.js", b"xxxx")]), "a.js", 8),
        ]
        for index, sample in enumerate(samples):
            with self.subTest(index=index):
                result = _closed(sample)
                self.assertFalse(result["ok"])
                self.assertIsInstance(result["errors"], list)

    def test_concurrent_store_does_not_delete_winner(self):
        from app.routes.dashboard import _store_version_files

        zip_a = _zip_bytes([("index.html", b"<!doctype html><html><body>A-WIN</body></html>")])
        zip_b = _zip_bytes([("index.html", b"<!doctype html><html><body>B-LOSE</body></html>")])
        validation_a = validate_zip_bytes(zip_a)
        validation_b = validate_zip_bytes(zip_b)
        self.assertTrue(validation_a["ok"] and validation_b["ok"])
        form = {"ingest_path": "static_zip", "html": ""}
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                public_id = "racepub1"
                results = []

                def run(label, payload, validation):
                    try:
                        stored = _store_version_files(
                            public_id, 1, form, payload, dict(validation)
                        )
                        results.append((label, "ok", stored[0].read_text(encoding="utf-8")))
                    except Exception as exc:
                        results.append((label, type(exc).__name__, str(exc)))

                first = threading.Thread(target=run, args=("A", zip_a, validation_a))
                second = threading.Thread(target=run, args=("B", zip_b, validation_b))
                first.start()
                second.start()
                first.join()
                second.join()
                version_dir = Path(tmp) / "games" / public_id / "v1"
                self.assertTrue(
                    version_dir.is_dir(),
                    f"winner directory missing; results={results}",
                )
                html = (version_dir / "index.html").read_text(encoding="utf-8")
                self.assertIn(html, (
                    "<!doctype html><html><body>A-WIN</body></html>",
                    "<!doctype html><html><body>B-LOSE</body></html>",
                ))
                self.assertEqual(sum(status == "ok" for _label, status, _detail in results), 1)
            finally:
                _restore_storage(originals)

    def test_second_store_of_different_payload_does_not_clobber(self):
        from app.routes.dashboard import _store_version_files

        zip_a = _zip_bytes([("index.html", b"<!doctype html><html><body>A</body></html>")])
        zip_b = _zip_bytes([("index.html", b"<!doctype html><html><body>B</body></html>")])
        form = {"ingest_path": "static_zip", "html": ""}
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                _store_version_files("seqpub01", 1, form, zip_a, dict(validate_zip_bytes(zip_a)))
                with self.assertRaises(FileExistsError):
                    _store_version_files("seqpub01", 1, form, zip_b, dict(validate_zip_bytes(zip_b)))
                html = (Path(tmp) / "games" / "seqpub01" / "v1" / "index.html").read_text(encoding="utf-8")
                self.assertIn(">A</body>", html)
            finally:
                _restore_storage(originals)

    def test_same_fingerprint_race_leaves_installed_version(self):
        from app.routes.dashboard import _store_version_files

        payload = _zip_bytes([("index.html", HTML)])
        validation = validate_zip_bytes(payload)
        form = {"ingest_path": "static_zip", "html": ""}
        with tempfile.TemporaryDirectory() as tmp:
            originals = _bind_storage(tmp)
            try:
                results = []

                def run():
                    try:
                        _store_version_files("samefp01", 1, form, payload, dict(validation))
                        results.append("ok")
                    except Exception as exc:
                        results.append(type(exc).__name__)

                threads = [threading.Thread(target=run) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                version_dir = Path(tmp) / "games" / "samefp01" / "v1"
                self.assertTrue(version_dir.is_dir(), results)
                self.assertEqual((version_dir / "index.html").read_bytes(), HTML)
                self.assertIn("ok", results)
            finally:
                _restore_storage(originals)


if __name__ == "__main__":
    unittest.main()
