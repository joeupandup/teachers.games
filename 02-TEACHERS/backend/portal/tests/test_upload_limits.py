from __future__ import annotations

import io
import os
import stat
import struct
import unittest
import zipfile
from pathlib import Path
from unittest import mock


os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "upload-limit-tests-use-no-real-secret")

from app import config  # noqa: E402
from app.services.game_validate import validate_html_document, validate_zip_bytes  # noqa: E402
from app.services.upload_limits import (  # noqa: E402
    EXTRACTED_GAME_MAX_BYTES,
    GAME_PACKAGE_MAX_BYTES,
    GamePackageTooLarge,
    GamePackageUploadLimit,
    UploadLimitConfigurationError,
)


ROOT = Path(__file__).resolve().parents[1]


class UploadLimitTests(unittest.TestCase):
    def test_central_boundary_is_exact_binary_fifty_mebibytes(self):
        self.assertEqual(50 * 1024 * 1024, GAME_PACKAGE_MAX_BYTES)
        self.assertEqual(250 * 1024 * 1024, EXTRACTED_GAME_MAX_BYTES)
        self.assertEqual(GAME_PACKAGE_MAX_BYTES, config.MAX_GAME_PACKAGE_BYTES)
        self.assertEqual("50 MB", config.GAME_PACKAGE_LIMIT.display_label)

        from app import create_app

        self.assertEqual(
            GAME_PACKAGE_MAX_BYTES + (3 * 1024 * 1024),
            create_app().config["MAX_CONTENT_LENGTH"],
        )

    def test_below_exact_and_above_boundary(self):
        limit = GamePackageUploadLimit()
        for size in (GAME_PACKAGE_MAX_BYTES - 1, GAME_PACKAGE_MAX_BYTES):
            with self.subTest(size=size):
                package = bytearray(size)
                self.assertEqual(size, limit.validate(package))
        with self.assertRaises(GamePackageTooLarge) as raised:
            limit.validate(bytearray(GAME_PACKAGE_MAX_BYTES + 1))
        self.assertEqual("The maximum game-package size is 50 MB.", str(raised.exception))

    def test_environment_cannot_weaken_or_raise_the_boundary(self):
        for value in ("0", "10485760", "36700160", "52428799", "52428801", "fifty"):
            with self.subTest(value=value), self.assertRaises(UploadLimitConfigurationError):
                GamePackageUploadLimit.from_environ({"MAX_GAME_PACKAGE_BYTES": value})

    def test_html_validator_uses_utf8_bytes_and_clear_error(self):
        overhead = len("<html></html>".encode("utf-8"))
        exact = "<html>" + ("x" * (GAME_PACKAGE_MAX_BYTES - overhead)) + "</html>"
        accepted = validate_html_document(exact)
        self.assertTrue(accepted["ok"], accepted["errors"])
        rejected = validate_html_document(exact + "x")
        self.assertFalse(rejected["ok"])
        self.assertIn("The maximum game-package size is 50 MB.", rejected["errors"])

        # Character-count validation would accept this; UTF-8 byte validation
        # must reject it because each character occupies two bytes.
        multibyte = "<html>" + ("é" * (GAME_PACKAGE_MAX_BYTES // 2)) + "</html>"
        self.assertLess(len(multibyte), GAME_PACKAGE_MAX_BYTES)
        self.assertFalse(validate_html_document(multibyte)["ok"])

    def test_archive_traversal_symlink_and_zip_bomb_are_rejected(self):
        traversal = io.BytesIO()
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            archive.writestr("../escape.html", "<html></html>")
        traversal_result = validate_zip_bytes(traversal.getvalue())
        self.assertFalse(traversal_result["ok"])
        self.assertTrue(any("Unsafe or forbidden path" in item for item in traversal_result["errors"]))

        symlink = io.BytesIO()
        with zipfile.ZipFile(symlink, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            entry = zipfile.ZipInfo("linked.html")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(entry, "target")
        symlink_result = validate_zip_bytes(symlink.getvalue())
        self.assertFalse(symlink_result["ok"])
        self.assertTrue(any("Symbolic links" in item for item in symlink_result["errors"]))

        special = io.BytesIO()
        with zipfile.ZipFile(special, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            entry = zipfile.ZipInfo("assets/pipe.bin")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFIFO | 0o600) << 16
            archive.writestr(entry, b"not-a-real-pipe")
        special_result = validate_zip_bytes(special.getvalue())
        self.assertFalse(special_result["ok"])
        self.assertTrue(any("Special archive entries" in item for item in special_result["errors"]))

        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.html", "A" * 200_000)
        result = validate_zip_bytes(bomb.getvalue())
        self.assertFalse(result["ok"])
        self.assertTrue(any("compression ratio" in error.lower() for error in result["errors"]))

    def test_browser_ready_zip_entry_layout_and_content_are_validated(self):
        def archive(files, compression=zipfile.ZIP_DEFLATED):
            payload = io.BytesIO()
            entries = files.items() if hasattr(files, "items") else files
            with zipfile.ZipFile(payload, "w", compression) as zf:
                for name, content in entries:
                    zf.writestr(name, content)
            return payload.getvalue()

        root = validate_zip_bytes(archive({
            "index.html": "<!doctype html><html><script src='game.js'></script></html>",
            "game.js": "window.gameReady=true",
        }))
        self.assertTrue(root["ok"], root)
        self.assertEqual(root["playable_entry"], "index.html")

        wrapped = validate_zip_bytes(archive({
            "dist/index.html": (
                "<!doctype html><html><link rel='stylesheet' "
                "href='https://cdn.example/game.css'><script src='assets/app.js'></script></html>"
            ),
            "dist/assets/app.js": (
                "import 'https://cdn.example/runtime.js'; window.gameReady=true"
            ),
            "dist/assets/game.wasm": b"\0asm\x01\0\0\0",
        }))
        self.assertTrue(wrapped["ok"], wrapped)
        self.assertEqual(wrapped["playable_entry"], "dist/index.html")
        self.assertEqual(wrapped["file_count"], 3)
        self.assertTrue(any("remote https" in item.lower() for item in wrapped["warnings"]))
        self.assertEqual(
            sum("remote https" in item.lower() for item in wrapped["warnings"]),
            1,
        )

        unrelated_tree = validate_zip_bytes(archive({
            "game/index.html": "<!doctype html><html></html>",
            "unrelated/tracker.js": "window.bad=true",
        }))
        self.assertFalse(unrelated_tree["ok"])
        self.assertTrue(any("top-level folder" in item for item in unrelated_tree["errors"]))

        insecure = validate_zip_bytes(archive({
            "index.html": "<!doctype html><script src='http://cdn.example/app.js'></script>",
        }))
        self.assertFalse(insecure["ok"])
        self.assertTrue(any("explicit HTTPS" in item for item in insecure["errors"]))

        nested_archive = validate_zip_bytes(archive({
            "index.html": "<!doctype html><html></html>",
            "assets/vendor.zip": b"PK\x03\x04",
        }))
        self.assertFalse(nested_archive["ok"])
        self.assertTrue(any("File type not allowed" in item for item in nested_archive["errors"]))

        dependency_tree = validate_zip_bytes(archive({
            "game/index.html": "<!doctype html><html></html>",
            "game/node_modules/vendor/app.js": "window.vendor=true",
        }))
        self.assertFalse(dependency_tree["ok"])
        self.assertTrue(any("Unsafe or forbidden path" in item for item in dependency_tree["errors"]))

        unsafe_cases = {
            "dot alias": [("index.html", "<!doctype html>"), ("./index.html", "duplicate")],
            "repeated separator": [("index.html", "<!doctype html>"), ("assets//app.js", "x")],
            "case collision": [("index.html", "<!doctype html>"), ("INDEX.HTML", "duplicate")],
            "drive relative": [("index.html", "<!doctype html>"), ("C:secret.txt", "x")],
            "backslash": [("index.html", "<!doctype html>"), ("assets\\app.js", "x")],
            "reserved name": [("index.html", "<!doctype html>"), ("assets/CON.txt", "x")],
            "forbidden config": [("index.html", "<!doctype html>"), (".env.production", "x")],
            "build manifest": [("index.html", "<!doctype html>"), ("package.json", "{}")],
            "index htm only": [("index.htm", "<!doctype html>")],
            "root absolute asset": [("index.html", "<!doctype html><script src='/assets/app.js'></script>")],
        }
        for label, entries in unsafe_cases.items():
            with self.subTest(label=label):
                unsafe_result = validate_zip_bytes(archive(entries))
                self.assertFalse(unsafe_result["ok"])

        extra_html = validate_zip_bytes(archive([
            ("index.html", "<!doctype html>"), ("other/index.html", "unfinished alternative")
        ]))
        self.assertTrue(extra_html["ok"], extra_html)
        self.assertEqual(extra_html['playable_entry'], 'index.html')

        overlong = "a" * 256
        self.assertFalse(validate_zip_bytes(archive({
            "index.html": "<!doctype html>",
            f"assets/{overlong}.js": "x",
        }))["ok"])

        disguised_nested = validate_zip_bytes(archive({
            "index.html": "<!doctype html>",
            "assets/payload.bin": b"JUNK" + archive({"hidden.txt": "nested"}),
        }, zipfile.ZIP_STORED))
        self.assertFalse(disguised_nested["ok"])
        self.assertTrue(any("nested archives" in item for item in disguised_nested["errors"]))

        disguised_executable = validate_zip_bytes(archive({
            "index.html": "<!doctype html>",
            "assets/payload.bin": b"MZ" + (b"\0" * 62),
        }, zipfile.ZIP_STORED))
        self.assertFalse(disguised_executable["ok"])
        self.assertTrue(any("native executable" in item for item in disguised_executable["errors"]))

        corrupt = bytearray(archive({
            "index.html": b"<!doctype html><html>CRC-CANARY</html>",
        }, zipfile.ZIP_STORED))
        marker = corrupt.find(b"CRC-CANARY")
        self.assertGreaterEqual(marker, 0)
        corrupt[marker] ^= 0x01
        corrupt_result = validate_zip_bytes(bytes(corrupt))
        self.assertFalse(corrupt_result["ok"])
        self.assertTrue(any("integrity check" in item for item in corrupt_result["errors"]))

        from app.routes.api_play import SAFE_ASSET_EXT
        from app.services.game_validate import ALLOWED_STATIC_EXT
        self.assertEqual(ALLOWED_STATIC_EXT, SAFE_ASSET_EXT)

    def test_unknown_archive_mode_is_rejected_before_archive_processing(self):
        for mode in ("typo", "source_project"):
            with self.subTest(mode=mode):
                result = validate_zip_bytes(b"not-even-opened", mode=mode)
                self.assertFalse(result["ok"])
                self.assertEqual(["Unsupported archive validation mode."], result["errors"])

    def test_archive_file_count_expanded_size_and_encryption_fail_closed(self):
        def package():
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
                archive.writestr("index.html", "<!doctype html><html>Game</html>")
                archive.writestr("asset.txt", "x" * 64)
            return buffer.getvalue()

        payload = package()
        self.assertTrue(validate_zip_bytes(payload)["ok"])
        # Use real ZIP structures, lowering only the policy limit under test.
        # A generic malformed-archive rejection must not satisfy these checks.
        # Several suites reload app modules; patch the configuration actually
        # held by this collected validator, not a later imported module.
        validation_config = validate_zip_bytes.__globals__["config"]
        with mock.patch.object(validation_config, "MAX_EXTRACTED_GAME_FILES", 1):
            result = validate_zip_bytes(payload)
        self.assertIn("Archive contains too many files.", result["errors"])

        with mock.patch.object(validation_config, "MAX_EXTRACTED_GAME_BYTES", 80):
            result = validate_zip_bytes(payload)
        self.assertIn("Uncompressed archive is too large (possible zip bomb).", result["errors"])

        with mock.patch.object(validation_config, "MAX_INDIVIDUAL_GAME_FILE_BYTES", 63):
            result = validate_zip_bytes(payload)
        self.assertIn("File too large inside ZIP: asset.txt", result["errors"])
        with mock.patch.object(validation_config, "MAX_INDIVIDUAL_GAME_FILE_BYTES", 64):
            self.assertTrue(validate_zip_bytes(payload)["ok"])

        encrypted = bytearray(payload)
        # Change both matching headers, leaving the directory, sizes and CRC
        # valid so the encryption policy is actually reached.
        for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            position = encrypted.index(signature) + offset
            flags = struct.unpack_from("<H", encrypted, position)[0]
            struct.pack_into("<H", encrypted, position, flags | 1)
        result = validate_zip_bytes(bytes(encrypted))
        self.assertIn("Encrypted archive entries are not supported: index.html", result["errors"])

        with mock.patch("app.services.game_validate.zipfile.ZipFile",
                        side_effect=UnicodeDecodeError("utf-8", b"x", 0, 1, "invalid")):
            malformed = validate_zip_bytes(payload)
        self.assertEqual(["Not a valid ZIP archive."], malformed["errors"])

    def test_frontend_and_docs_have_the_central_value_and_no_obsolete_labels(self):
        files = [
            ROOT / "app" / "config.py",
            ROOT / "app" / "factory.py",
            ROOT / "app" / "static" / "js" / "portal.js",
            ROOT / "app" / "static" / "js" / "locales" / "en.js",
            ROOT / "app" / "templates" / "dashboard" / "game_new.html",
            ROOT / "app" / "templates" / "dashboard" / "game_edit.html",
            ROOT / "app" / "templates" / "public" / "publish_guide.html",
            ROOT / ".env.example",
        ]
        combined = "\n".join(path.read_text(encoding="utf-8") for path in files)
        self.assertIn("52428800", combined)
        self.assertIn("50 MB", combined)
        for obsolete in ("1.5 MB", "1.5&nbsp;MB", "1500000", "1_500_000", "25_000_000"):
            self.assertNotIn(obsolete, combined)


if __name__ == "__main__":
    unittest.main()
