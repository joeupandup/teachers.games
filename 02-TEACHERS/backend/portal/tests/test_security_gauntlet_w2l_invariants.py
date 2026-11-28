"""Wave-2 Lane L: every SECURITY_INVARIANTS.md rule is a machine assertion.

Checks import and call real Portal functions. Markdown string presence is
never the only proof that an invariant holds.
"""
from __future__ import annotations

import hashlib
import html as html_module
import inspect
import io
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import zipfile
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
from tests.security_workspace import WORKSPACE
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "w2l-invariants-secret-key-32chars!")

from app.services.game_validate import (  # noqa: E402
    MAX_ARCHIVE_PATH_DEPTH,
    MAX_ZIP_CENTRAL_DIRECTORY_BYTES,
    _safe_member,
    _zip_directory_preflight,
    extract_zip_to,
    validate_html_document,
    validate_thumbnail,
    validate_zip_bytes,
)
from app.services.upload_limits import (  # noqa: E402
    EXTRACTED_GAME_MAX_BYTES,
    EXTRACTED_GAME_MAX_FILES,
    GAME_PACKAGE_MAX_BYTES,
    INDIVIDUAL_FILE_MAX_BYTES,
    MAX_COMPRESSION_RATIO,
    GamePackageTooLarge,
    GamePackageUploadLimit,
    UploadLimitConfigurationError,
)
from app.storage_paths import (  # noqa: E402
    StoragePathError,
    normalize_storage_key,
    path_for_database,
)
from app.routes.api_play import (  # noqa: E402
    _game_document_csp,
    player_surface_kind,
)
from app.services.auth_service import admin_required  # noqa: E402
from app.services.csrf import csrf_protect, validate_csrf  # noqa: E402
from app.services.terminal_capability import hash_jti  # noqa: E402


DEPLOYABLE_WORKER = ROOT.parent / "cloudflare" / "player-worker.js"
FIXTURE_WORKER = ROOT / "tests" / "fixtures" / "cloudflare-player" / "player-worker.js"
FIXTURE_README = ROOT / "tests" / "fixtures" / "cloudflare-player" / "README.md"
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _zip_bytes(files, compression=zipfile.ZIP_STORED):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


def _eocd_offset(data: bytes) -> int:
    offset = data.rfind(b"PK\x05\x06")
    if offset < 0:
        raise AssertionError("test ZIP missing EOCD")
    return offset


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "w2l.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "w2l-invariants-secret-key-32chars!",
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
        "TERMINAL_LAUNCH_ENABLED": "0",
        "STORAGE_BACKEND": "local",
        "MAX_GAME_PACKAGE_BYTES": "52428800",
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _config_subprocess(code, **overrides):
    env = {
        name: os.environ[name]
        for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
        if name in os.environ
    }
    with tempfile.TemporaryDirectory() as tmp:
        env.update({
            "PYTHONPATH": str(ROOT),
            "PYTHONPYCACHEPREFIX": str(Path(tmp) / "pycache"),
            "CBG_SKIP_DOTENV": "1",
            "CBG_DEV": "0",
            "CBG_ENVIRONMENT": "production",
            "SECRET_KEY": "production-w2l-secret-key-32chars!!",
            "PUBLIC_BASE_URL": "https://portal.classboardgames.com",
            "PORTAL_ORIGIN": "https://portal.classboardgames.com",
            "SESSION_COOKIE_SECURE": "1",
            "BASE_PATH": "",
            "STORAGE_ROOT": tmp,
            "DATABASE_PATH": str(Path(tmp) / "portal.sqlite3"),
            "DATABASE_URL": "",
            "MAX_GAME_PACKAGE_BYTES": "52428800",
            "TERMINAL_LAUNCH_ENABLED": "0",
            "STORAGE_BACKEND": "local",
        })
        env.update({key: value for key, value in overrides.items() if value is not None})
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
        return subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=str(ROOT),
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )


# Numbered invariant → test method names (report mapping source).
INVARIANT_TO_TESTS = {
    1: ("PortalAppInvariantTests.test_i01_creator_identity_is_session_not_form_owner_id",),
    2: ("PortalAppInvariantTests.test_i02_creator_cannot_touch_another_creators_unpublished_game",),
    3: ("PortalAppInvariantTests.test_i03_authenticated_teacher_is_not_admin",),
    4: ("PortalAppInvariantTests.test_i04_moderator_cannot_manage_users_categories_or_audit",),
    5: ("PortalAppInvariantTests.test_i05_csrf_required_on_portal_post_except_player_surfaces",),
    6: ("UnitUploadTests.test_i06_archives_are_data_and_never_executed",),
    7: ("UnitUploadTests.test_i07_archive_members_cannot_escape_version_directory",),
    8: ("UnitUploadTests.test_i08_forbidden_path_components_are_rejected",),
    9: ("UnitUploadTests.test_i09_collisions_symlinks_specials_encryption_zip64_nested_rejected",),
    10: ("UnitUploadTests.test_i10_package_and_expansion_limits_are_independent_and_exact",),
    11: ("UnitUploadTests.test_i11_central_directory_is_preflighted_before_zipinfo",),
    12: ("PortalAppInvariantTests.test_i12_public_id_is_server_generated_token_hex",),
    13: ("UnitStoragePathTests.test_i13_new_storage_keys_are_relative_posix_inside_storage",),
    14: ("PortalAppInvariantTests.test_i14_versions_are_immutable_and_retries_need_exact_pending",),
    15: ("PortalAppInvariantTests.test_i15_unvalidated_content_cannot_become_published",),
    16: ("PortalAppInvariantTests.test_i16_publish_moves_pointer_and_does_not_rewrite_old_vn",),
    17: ("PortalAppInvariantTests.test_i17_public_game_is_a_complete_version_tree",),
    18: ("PortalAppInvariantTests.test_i18_non_published_statuses_are_not_public_play_frame",),
    19: ("UnitPlayerCspTests.test_i19_game_csp_sandboxes_without_allow_same_origin",),
    20: ("UnitPlayerCspTests.test_i20_player_deny_directives_are_none",),
    21: ("PortalAppInvariantTests.test_i21_play_frame_and_assets_do_not_touch_portal_session",),
    22: ("PortalAppInvariantTests.test_i22_html_asset_is_415_and_svg_has_script_src_none",),
    23: ("PortalAppInvariantTests.test_i23_draft_bootstrap_stays_on_portal_and_token_never_reaches_js",),
    24: ("PortalAppInvariantTests.test_i24_preview_handle_and_cookie_bind_identity_fields",),
    25: ("PortalAppInvariantTests.test_i25_player_base_url_must_be_a_different_origin",),
    26: ("UnitPlayerCspTests.test_i26_deployable_worker_matches_fixture_and_blocks_preview_routes",),
    27: ("ConfigSubprocessTests.test_i27_staging_and_production_host_cookie_names",),
    28: ("PortalAppInvariantTests.test_i28_session_cookies_are_host_only_httponly_samesite_lax",),
    29: ("ConfigSubprocessTests.test_i29_production_secret_key_cannot_be_default_or_short",),
    30: ("ConfigSubprocessTests.test_i30_terminal_launch_remains_mechanically_closed",),
    31: ("ConfigSubprocessTests.test_i31_launch_hmac_keys_are_not_secret_key_and_are_not_logged",),
    32: ("ConfigSubprocessTests.test_i32_portal_has_no_r2_ingest_or_queue_consumer",),
}


class InvariantCoverageTests(unittest.TestCase):
    def test_every_numbered_invariant_has_a_real_function_check(self):
        self.assertEqual(set(INVARIANT_TO_TESTS), set(range(1, 33)))
        suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        found = set()

        def walk(item):
            if isinstance(item, unittest.TestSuite):
                for child in item:
                    walk(child)
                return
            found.add(f"{item.__class__.__name__}.{item._testMethodName}")

        walk(suite)
        missing = []
        for number, names in INVARIANT_TO_TESTS.items():
            for name in names:
                if name not in found:
                    missing.append((number, name))
        self.assertEqual(missing, [], f"mapped tests missing from suite: {missing}")


class UnitUploadTests(unittest.TestCase):
    def test_i06_archives_are_data_and_never_executed(self):
        import app.routes.dashboard as dashboard
        import app.services.game_validate as game_validate

        for module in (game_validate, dashboard):
            source = inspect.getsource(module)
            self.assertNotIn("subprocess", source)
            self.assertNotIn("os.system", source)
            self.assertNotRegex(source, r"\beval\(")
            self.assertNotRegex(source, r"\bexec\(")
            self.assertNotIn("Popen", source)
        self.assertIn("without executing", inspect.getdoc(dashboard._run_ingest_validation))
        payload = _zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("game.js", "window.ok=true"),
        ])
        result = validate_zip_bytes(payload)
        self.assertTrue(result["ok"], result)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "v1"
            extract_zip_to(payload, dest)
            written = {path.name for path in dest.rglob("*") if path.is_file()}
            self.assertEqual(written, {"index.html", "game.js"})

    def test_i07_archive_members_cannot_escape_version_directory(self):
        payload = _zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("../escape.js", "stolen"),
        ])
        self.assertFalse(validate_zip_bytes(payload)["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "games" / "abc" / "v1"
            with self.assertRaises(ValueError):
                extract_zip_to(payload, dest)
            self.assertFalse((Path(tmp) / "games" / "abc" / "escape.js").exists())
            self.assertFalse((Path(tmp) / "escape.js").exists())

    def test_i08_forbidden_path_components_are_rejected(self):
        names = (
            "../escape.html",
            "foo/../bar.js",
            "foo/./bar.js",
            "foo//bar.js",
            "/absolute.js",
            "assets\\escape.js",
            "foo/\x00bar.js",
            "CON.js",
            "aux.txt",
            "nul.css",
            "com1.js",
            "lpt9.js",
            "",
            ".",
            "..",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertIsNone(_safe_member(name) if name else _safe_member(""))
                if not name or name in {".", ".."} or "\x00" in name:
                    continue
                try:
                    payload = _zip_bytes([
                        ("index.html", "<!doctype html><html></html>"),
                        (name, "x"),
                    ])
                except (ValueError, OSError, IndexError):
                    continue
                result = validate_zip_bytes(payload)
                self.assertFalse(result["ok"], result)

    def test_i09_collisions_symlinks_specials_encryption_zip64_nested_rejected(self):
        casefold = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("assets/App.js", "a"),
            ("assets/app.js", "b"),
        ]))
        self.assertFalse(casefold["ok"])

        nfc = "café.js"
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertNotEqual(nfc, nfd)
        nfc_collision = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (f"assets/{nfc}", b"a"),
            (f"assets/{nfd}", b"b"),
        ]))
        self.assertFalse(nfc_collision["ok"])
        self.assertTrue(any("Duplicate" in item for item in nfc_collision["errors"]))

        symlink = io.BytesIO()
        with zipfile.ZipFile(symlink, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            entry = zipfile.ZipInfo("linked.js")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(entry, "target")
        self.assertTrue(any("Symbolic links" in item for item in validate_zip_bytes(symlink.getvalue())["errors"]))

        special = io.BytesIO()
        with zipfile.ZipFile(special, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            entry = zipfile.ZipInfo("assets/pipe.bin")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFIFO | 0o600) << 16
            archive.writestr(entry, b"not-a-pipe")
        self.assertTrue(
            any("Special archive entries" in item for item in validate_zip_bytes(special.getvalue())["errors"])
        )

        encrypted = bytearray(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("secret.js", "window.x=1"),
        ]))
        pos = 0
        while True:
            loc = encrypted.find(b"PK\x03\x04", pos)
            if loc < 0:
                break
            name_len = struct.unpack_from("<H", encrypted, loc + 26)[0]
            name = bytes(encrypted[loc + 30:loc + 30 + name_len])
            if name == b"secret.js":
                flag = struct.unpack_from("<H", encrypted, loc + 6)[0]
                struct.pack_into("<H", encrypted, loc + 6, flag | 0x1)
            pos = loc + 4
        pos = 0
        while True:
            loc = encrypted.find(b"PK\x01\x02", pos)
            if loc < 0:
                break
            name_len = struct.unpack_from("<H", encrypted, loc + 28)[0]
            name = bytes(encrypted[loc + 46:loc + 46 + name_len])
            if name == b"secret.js":
                flag = struct.unpack_from("<H", encrypted, loc + 8)[0]
                struct.pack_into("<H", encrypted, loc + 8, flag | 0x1)
            pos = loc + 4
        encrypted_result = validate_zip_bytes(bytes(encrypted))
        self.assertFalse(encrypted_result["ok"])
        self.assertTrue(any("Encrypted" in item for item in encrypted_result["errors"]))

        zip64 = bytearray(_zip_bytes([("index.html", "<!doctype html><html></html>")]))
        eocd = _eocd_offset(bytes(zip64))
        struct.pack_into("<H", zip64, eocd + 8, 0xFFFF)
        struct.pack_into("<H", zip64, eocd + 10, 0xFFFF)
        zip64_result = validate_zip_bytes(bytes(zip64))
        self.assertFalse(zip64_result["ok"])
        self.assertTrue(any("ZIP64" in item for item in zip64_result["errors"]))

        nested = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("assets/payload.bin", b"PK\x03\x04" + b"\x00" * 32),
        ]))
        self.assertFalse(nested["ok"])
        self.assertTrue(any("nested archives" in item for item in nested["errors"]))

    def test_i10_package_and_expansion_limits_are_independent_and_exact(self):
        from app import config

        self.assertEqual(GAME_PACKAGE_MAX_BYTES, 50 * 1024 * 1024)
        self.assertEqual(EXTRACTED_GAME_MAX_BYTES, 250 * 1024 * 1024)
        self.assertEqual(EXTRACTED_GAME_MAX_FILES, 5000)
        self.assertEqual(INDIVIDUAL_FILE_MAX_BYTES, 25 * 1024 * 1024)
        self.assertEqual(MAX_COMPRESSION_RATIO, 100)
        self.assertEqual(MAX_ARCHIVE_PATH_DEPTH, 24)
        self.assertEqual(config.MAX_GAME_PACKAGE_BYTES, GAME_PACKAGE_MAX_BYTES)
        self.assertEqual(config.MAX_EXTRACTED_GAME_BYTES, EXTRACTED_GAME_MAX_BYTES)
        self.assertEqual(config.MAX_EXTRACTED_GAME_FILES, EXTRACTED_GAME_MAX_FILES)
        self.assertEqual(config.MAX_INDIVIDUAL_GAME_FILE_BYTES, INDIVIDUAL_FILE_MAX_BYTES)
        self.assertEqual(config.MAX_GAME_COMPRESSION_RATIO, MAX_COMPRESSION_RATIO)
        limit = GamePackageUploadLimit()
        self.assertEqual(limit.validate(bytearray(GAME_PACKAGE_MAX_BYTES)), GAME_PACKAGE_MAX_BYTES)
        with self.assertRaises(GamePackageTooLarge):
            limit.validate(bytearray(GAME_PACKAGE_MAX_BYTES + 1))
        for value in ("0", "10485760", "52428799", "52428801"):
            with self.assertRaises(UploadLimitConfigurationError):
                GamePackageUploadLimit.from_environ({"MAX_GAME_PACKAGE_BYTES": value})
        deep = "/".join(["n"] * (MAX_ARCHIVE_PATH_DEPTH + 1)) + "/x.js"
        self.assertFalse(validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (deep, "x"),
        ]))["ok"])

    def test_i11_central_directory_is_preflighted_before_zipinfo(self):
        normal = _zip_bytes([("index.html", "<!doctype html><html></html>")])
        self.assertIsNone(_zip_directory_preflight(normal))
        huge_cd = bytearray(normal)
        eocd = _eocd_offset(normal)
        struct.pack_into("<I", huge_cd, eocd + 12, MAX_ZIP_CENTRAL_DIRECTORY_BYTES + 1)
        self.assertEqual(
            _zip_directory_preflight(bytes(huge_cd)),
            "ZIP central directory is too large.",
        )
        self.assertEqual(
            validate_zip_bytes(bytes(huge_cd))["errors"],
            ["ZIP central directory is too large."],
        )
        missing = normal[:-22]
        self.assertIsNone(_zip_directory_preflight(missing))
        self.assertFalse(validate_zip_bytes(missing)["ok"])


class UnitStoragePathTests(unittest.TestCase):
    def test_i13_new_storage_keys_are_relative_posix_inside_storage(self):
        key = normalize_storage_key("games/abc/v1/index.html")
        self.assertEqual(key, "games/abc/v1/index.html")
        for bad in (
            "/tmp/games/x",
            "games\\abc\\v1\\index.html",
            "games/abc/../etc/passwd",
            "games/abc/\x00v1/index.html",
            "",
            ".",
            "C:/Windows/system.ini",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(StoragePathError):
                    normalize_storage_key(bad)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "storage"
            inside = root / "games" / "abc" / "v1" / "index.html"
            inside.parent.mkdir(parents=True)
            inside.write_text("x", encoding="utf-8")
            stored = path_for_database(inside, root=root, preserve_legacy_absolute=False)
            self.assertEqual(stored, "games/abc/v1/index.html")
            outside = Path(tmp) / "other" / "index.html"
            outside.parent.mkdir(parents=True)
            outside.write_text("y", encoding="utf-8")
            with self.assertRaises(StoragePathError):
                path_for_database(outside, root=root, preserve_legacy_absolute=False)


class UnitPlayerCspTests(unittest.TestCase):
    def _flask_csp(self):
        from flask import Flask

        app = Flask("w2l-csp")
        app.config["PUBLIC_BASE_URL"] = "https://classboardgames.com/upload"
        app.config["PLAYER_FRAME_ANCESTORS"] = ""
        with app.app_context():
            return _game_document_csp(allow_remote_https=True)

    def test_i19_game_csp_sandboxes_without_allow_same_origin(self):
        csp = self._flask_csp()
        # D101: our games may use their own Submit buttons; form-action 'none' keeps every form from sending.
        self.assertTrue(csp.startswith("sandbox allow-scripts allow-pointer-lock allow-forms;"))
        self.assertIn("form-action 'none'", csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertNotIn("allow-top-navigation", csp)
        worker = FIXTURE_WORKER.read_text(encoding="utf-8")
        self.assertIn("sandbox allow-scripts allow-pointer-lock", worker)
        self.assertNotIn("allow-same-origin", worker)
        self.assertNotIn("allow-forms", worker)  # the reviewed Cloudflare worker keeps the stricter box

    def test_i20_player_deny_directives_are_none(self):
        csp = self._flask_csp()
        for directive in (
            "connect-src 'none'",
            "form-action 'none'",
            "frame-src 'none'",
            "object-src 'none'",
            "child-src 'none'",
        ):
            self.assertIn(directive, csp)
        worker = FIXTURE_WORKER.read_text(encoding="utf-8")
        for directive in (
            "connect-src 'none'",
            "form-action 'none'",
            "frame-src 'none'",
            "object-src 'none'",
            "child-src 'none'",
        ):
            self.assertIn(directive, worker, f"worker CSP missing {directive}")

    def test_i26_deployable_worker_matches_fixture_and_blocks_preview_routes(self):
        from tests.test_security_gauntlet_w2i_worker import REVIEWED_PLAYER_WORKER_SHA256

        self.assertTrue(FIXTURE_WORKER.is_file())
        self.assertTrue(DEPLOYABLE_WORKER.is_file())
        fixture_bytes = FIXTURE_WORKER.read_bytes()
        deployable_bytes = DEPLOYABLE_WORKER.read_bytes()
        self.assertEqual(
            hashlib.sha256(fixture_bytes).hexdigest(),
            REVIEWED_PLAYER_WORKER_SHA256,
        )
        self.assertEqual(
            hashlib.sha256(deployable_bytes).hexdigest(),
            REVIEWED_PLAYER_WORKER_SHA256,
        )
        self.assertEqual(
            hashlib.sha256(fixture_bytes).hexdigest(),
            hashlib.sha256(deployable_bytes).hexdigest(),
        )
        text = fixture_bytes.decode("utf-8")
        self.assertNotIn("/_preview/", text)
        self.assertIn("_preview_session", text)
        self.assertIn("decodedAssetMatch[1]", text)
        self.assertIn(".test(decodedAssetMatch[1])", text)
        deny_block = text.split("decodedAssetMatch[1]", 1)[1][:400]
        self.assertIn('status: 404', deny_block)
        self.assertIn("return { error: \"Not found\", status: 404 }", text)
        self.assertIn("headers.delete(name)", text)
        self.assertIn('"set-cookie"', text)
        self.assertIn("access-control-allow-origin", text)
        self.assertIn("cross-origin", text)
        digest = hashlib.sha256(fixture_bytes).hexdigest()
        self.assertIn(digest, FIXTURE_README.read_text(encoding="utf-8"))


class ConfigSubprocessTests(unittest.TestCase):
    def test_i27_staging_and_production_host_cookie_names(self):
        cookie_probe = (
            "from app import create_app, config; "
            "app=create_app(); "
            "r=app.test_client().get('/login', base_url=config.PUBLIC_BASE_URL); "
            "print(config.SESSION_COOKIE_NAME); "
            "print(r.headers.get('Set-Cookie','') or '')"
        )
        production = _config_subprocess(cookie_probe)
        self.assertEqual(production.returncode, 0, production.stderr)
        prod_lines = [line for line in production.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(prod_lines), 2, production.stdout)
        self.assertEqual(prod_lines[0], "__Host-cbg_portal_session")
        self.assertTrue(
            prod_lines[1].startswith("__Host-cbg_portal_session="),
            prod_lines[1],
        )
        self.assertIn("Secure", prod_lines[1])
        self.assertNotIn("Domain=", prod_lines[1])

        staging = _config_subprocess(
            cookie_probe,
            CBG_ENVIRONMENT="staging",
            PUBLIC_BASE_URL="https://portal-staging.classboardgames.com",
            PORTAL_ORIGIN="https://portal-staging.classboardgames.com",
            PORTAL_RELEASE="w2l-staging-test-release",
            TERMINAL_ORIGIN="https://classboard-terminal-worker-staging.joeupandup.workers.dev",
        )
        self.assertEqual(staging.returncode, 0, staging.stderr)
        stage_lines = [line for line in staging.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(stage_lines), 2, staging.stdout)
        self.assertEqual(stage_lines[0], "__Host-cbg_portal_staging")
        self.assertTrue(
            stage_lines[1].startswith("__Host-cbg_portal_staging="),
            stage_lines[1],
        )

    def test_i29_production_secret_key_cannot_be_default_or_short(self):
        for secret in (
            "dev-only-change-me-classboard-games-portal",
            "change-me",
            "secret",
            "short",
            "12345678901234567890123",
        ):
            with self.subTest(secret=secret):
                completed = _config_subprocess("from app import config", SECRET_KEY=secret)
                self.assertEqual(completed.returncode, 2, completed.stderr)

    def test_i30_terminal_launch_remains_mechanically_closed(self):
        closed = _config_subprocess(
            "from app import config; print(config.TERMINAL_LAUNCH_ENABLED, "
            "config.TERMINAL_LIFECYCLE_IMPLEMENTED)"
        )
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertEqual(closed.stdout.strip(), "False False")

        launch = _config_subprocess(
            "from app import config",
            CBG_ENVIRONMENT="staging",
            PUBLIC_BASE_URL="https://portal-staging.classboardgames.com",
            PORTAL_ORIGIN="https://portal-staging.classboardgames.com",
            PORTAL_RELEASE="w2l-staging-test-release",
            TERMINAL_ORIGIN="https://classboard-terminal-worker-staging.joeupandup.workers.dev",
            TERMINAL_LAUNCH_ENABLED="1",
            LAUNCH_HMAC_KEYRING=json.dumps({
                "stage_2026": "test-only-launch-signing-key-is-separate-000000",
            }),
            LAUNCH_HMAC_ACTIVE_KID="stage_2026",
        )
        self.assertEqual(launch.returncode, 2)
        self.assertIn("lifecycle reconciliation", launch.stderr)
        self.assertNotIn("test-only-launch-signing-key-is-separate-000000", launch.stderr)

        production_launch = _config_subprocess(
            "from app import config",
            TERMINAL_LAUNCH_ENABLED="1",
        )
        self.assertEqual(production_launch.returncode, 2)

    def test_i31_launch_hmac_keys_are_not_secret_key_and_are_not_logged(self):
        TEST_FLASK_SECRET = "production-w2l-secret-key-32chars!!"
        reused = _config_subprocess(
            "from app import config",
            CBG_ENVIRONMENT="staging",
            PUBLIC_BASE_URL="https://portal-staging.classboardgames.com",
            PORTAL_ORIGIN="https://portal-staging.classboardgames.com",
            PORTAL_RELEASE="w2l-staging-test-release",
            TERMINAL_ORIGIN="https://classboard-terminal-worker-staging.joeupandup.workers.dev",
            TERMINAL_LAUNCH_ENABLED="1",
            LAUNCH_HMAC_KEYRING=json.dumps({"stage_2026": TEST_FLASK_SECRET}),
            LAUNCH_HMAC_ACTIVE_KID="stage_2026",
            SECRET_KEY=TEST_FLASK_SECRET,
        )
        self.assertEqual(reused.returncode, 2)
        self.assertNotIn(TEST_FLASK_SECRET, reused.stdout + reused.stderr)
        self.assertTrue(hash_jti("launch-jti-value").startswith(""))
        self.assertNotEqual(hash_jti("launch-jti-value"), "launch-jti-value")
        self.assertNotIn("launch-jti-value", hash_jti("launch-jti-value"))
        launch_template = (
            ROOT / "app" / "templates" / "terminal_integration" / "launch.html"
        ).read_text(encoding="utf-8")
        self.assertIn("capability", launch_template)
        self.assertNotIn("LAUNCH_HMAC", launch_template)
        self.assertNotIn("SECRET_KEY", launch_template)

    def test_i32_portal_has_no_r2_ingest_or_queue_consumer(self):
        local = _config_subprocess(
            "from app import config; print(config.STORAGE_BACKEND)"
        )
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertEqual(local.stdout.strip(), "local")
        for backend in ("r2", "R2", "s3", "queue", "cloudflare"):
            with self.subTest(backend=backend):
                completed = _config_subprocess(
                    "from app import config",
                    STORAGE_BACKEND=backend,
                )
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn("STORAGE_BACKEND=local only", completed.stderr)
        routes = _config_subprocess(
            "from app import create_app; "
            "print('\\n'.join(sorted(str(rule) for rule in create_app().url_map.iter_rules())))"
        )
        self.assertEqual(routes.returncode, 0, routes.stderr)
        self.assertNotIn("/ingest", routes.stdout)
        self.assertNotIn("r2", routes.stdout.lower())
        blob = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "app").rglob("*.py"))
        self.assertNotIn("import celery", blob)
        self.assertNotIn("from celery", blob)
        self.assertNotIn("from rq ", blob)
        self.assertNotIn("import boto3", blob)
        self.assertNotIn("Cloudflare Queue", blob)


class PortalAppInvariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config as app_config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(app_config.STORAGE)
        cls.config = app_config

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self.client = self.app.test_client()
        self.app.config["PLAYER_BASE_URL"] = ""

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
                    f"{username}@example.test",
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
        client = client or self.app.test_client()
        response = self._post(
            "/login",
            {"login": username, "password": "SecurePass!23"},
            client=client,
        )
        response.close()
        return client

    def _licence_id(self):
        from app.db import fetchone, get_db

        with get_db() as db:
            return fetchone(db, "SELECT id FROM licences WHERE slug = 'cc-by-4'")["id"]

    def _create_game(self, client, title, action="draft", attested=False, html=None):
        payload = {
            "title": title,
            "ingest_path": "paste",
            "html": html or "<!DOCTYPE html><html><body><button>Play</button></body></html>",
            "licence_id": str(self._licence_id()),
            "action": action,
        }
        if attested:
            payload["ownership_attested"] = "1"
        return self._post(
            "/dashboard/games/new",
            payload,
            client=client,
            content_type="multipart/form-data",
        )

    def _last_game(self, username):
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            return fetchone(
                db,
                "SELECT * FROM games WHERE owner_id = ? ORDER BY id DESC LIMIT 1",
                (owner["id"],),
            )

    def test_i01_creator_identity_is_session_not_form_owner_id(self):
        import app.routes.dashboard as dashboard

        source = inspect.getsource(dashboard)
        self.assertNotIn('request.form.get("owner_id")', source)
        self.assertNotIn("request.form.get('owner_id')", source)
        self.assertIn('g.user["id"]', source)
        self._create_user("ownerone")
        self._create_user("ownertwo")
        client = self._login("ownerone")
        response = self._post(
            "/dashboard/games/new",
            {
                "title": "Bound Game",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>Play</body></html>",
                "licence_id": str(self._licence_id()),
                "action": "draft",
                "owner_id": "2",
                "public_id": "../other",
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        game = self._last_game("ownerone")
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", ("ownerone",))
        self.assertEqual(game["owner_id"], owner["id"])
        self.assertNotEqual(game["public_id"], "../other")

    def test_i02_creator_cannot_touch_another_creators_unpublished_game(self):
        self._create_user("alice")
        self._create_user("bob")
        alice = self._login("alice")
        created = self._create_game(alice, "Alice Draft", action="draft")
        self.assertEqual(created.status_code, 302)
        game = self._last_game("alice")
        bob = self._login("bob")
        stolen = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "publish",
                "title": "Stolen",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
            },
            client=bob,
        )
        self.assertEqual(stolen.status_code, 404)
        rollback = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {"action": "rollback", "version_number": "1"},
            client=bob,
        )
        self.assertEqual(rollback.status_code, 404)
        self.assertEqual(bob.get(f"/play-frame/{game['slug']}").status_code, 404)
        self.assertEqual(bob.get(f"/download/{game['slug']}.zip").status_code, 404)
        self.assertEqual(bob.get(f"/download/{game['slug']}.html").status_code, 404)
        self.assertEqual(bob.get(f"/games/{game['slug']}/source").status_code, 404)

    def test_i03_authenticated_teacher_is_not_admin(self):
        self._create_user("plainteacher")
        client = self._login("plainteacher")
        for path in ("/admin", "/admin/users", "/admin/games", "/admin/categories", "/admin/audit"):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 403)

    def test_i04_moderator_cannot_manage_users_categories_or_audit(self):
        endpoints = inspect.getsource(admin_required)
        self.assertIn("admin.home", endpoints)
        self.assertIn("admin.games", endpoints)
        self.assertIn("admin.reports", endpoints)
        self.assertNotIn("admin.users", endpoints)
        self.assertNotIn("admin.categories", endpoints)
        self.assertNotIn("admin.audit", endpoints)
        self._create_user("moduser", role="moderator")
        client = self._login("moduser")
        for allowed in ("/admin", "/admin/games", "/admin/reports"):
            self.assertEqual(client.get(allowed).status_code, 200, allowed)
        for forbidden in ("/admin/users", "/admin/categories", "/admin/audit"):
            self.assertEqual(client.get(forbidden).status_code, 403, forbidden)

    def test_i05_csrf_required_on_portal_post_except_player_surfaces(self):
        self.assertTrue(callable(validate_csrf))
        self.assertTrue(callable(csrf_protect))
        self._create_user("csrfuser")
        client = self._login("csrfuser")
        missing = client.post(
            "/dashboard/games/new",
            data={
                "title": "CSRF Game",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>Play</body></html>",
                "licence_id": str(self._licence_id()),
                "action": "publish",
                "ownership_attested": "1",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(missing.status_code, 400)

        token = self._csrf(client)
        query_only = client.post(
            "/dashboard/games/new",
            query_string={"csrf_token": token},
            data={
                "title": "CSRF Query",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>Play</body></html>",
                "licence_id": str(self._licence_id()),
                "action": "draft",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(query_only.status_code, 400)

        header_ok = client.post(
            "/dashboard/games/new",
            data={
                "title": "CSRF Header",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>Play</body></html>",
                "licence_id": str(self._licence_id()),
                "action": "draft",
            },
            headers={"X-CSRF-Token": self._csrf(client)},
            content_type="multipart/form-data",
        )
        self.assertEqual(header_ok.status_code, 302)

        published = self._create_game(client, "CSRF Playable", action="publish", attested=True)
        self.assertEqual(published.status_code, 302)
        game = self._last_game("csrfuser")
        player_post = self.app.test_client().post(f"/play-frame/{game['slug']}")
        self.assertEqual(player_post.status_code, 405)
        self.assertNotEqual(player_post.status_code, 400)
        self.assertTrue(player_surface_kind(f"/play-frame/{game['slug']}"))
        self.assertTrue(player_surface_kind(f"/game-asset/{game['slug']}/game.js"))
        self.assertFalse(player_surface_kind("/dashboard/games/new"))

    def test_i12_public_id_is_server_generated_token_hex(self):
        import app.routes.dashboard as dashboard

        self.assertIn("secrets.token_hex", inspect.getsource(dashboard))
        self._create_user("hexuser")
        client = self._login("hexuser")
        self._create_game(client, "Hex Game", action="draft")
        game = self._last_game("hexuser")
        self.assertRegex(game["public_id"], r"^[0-9a-f]{16}$")
        self.assertNotIn("/", game["public_id"])
        self.assertNotIn("..", game["public_id"])

    def test_i14_versions_are_immutable_and_retries_need_exact_pending(self):
        import app.routes.dashboard as dashboard

        self._create_user("immutuser")
        client = self._login("immutuser")
        self._create_game(client, "Immutable", action="publish", attested=True)
        game = self._last_game("immutuser")
        version_dir = self.storage / "games" / game["public_id"] / "v1"
        original = (version_dir / "index.html").read_bytes()
        with self.assertRaises(FileExistsError):
            dashboard._store_version_files(
                game["public_id"],
                1,
                {"html": "<!DOCTYPE html><html><body>other</body></html>", "ingest_path": "paste"},
                None,
                {"ok": True, "playable_entry": "index.html", "file_count": 1, "byte_size": 12},
            )
        self.assertEqual((version_dir / "index.html").read_bytes(), original)
        fingerprint = dashboard._version_fingerprint(
            {"html": "<!DOCTYPE html><html><body>retry</body></html>", "ingest_path": "paste"},
            None,
        )
        other = dict(fingerprint)
        other["sha256"] = "0" * 64
        dashboard._write_pending_marker(game["public_id"], 2, other)
        with self.assertRaises(FileExistsError):
            dashboard._store_version_files(
                game["public_id"],
                2,
                {"html": "<!DOCTYPE html><html><body>retry</body></html>", "ingest_path": "paste"},
                None,
                {"ok": True, "playable_entry": "index.html", "file_count": 1, "byte_size": 12},
            )

    def test_i15_unvalidated_content_cannot_become_published(self):
        self._create_user("scripter")
        client = self._login("scripter")
        response = self._create_game(
            client,
            "Encoded JS",
            action="publish",
            attested=True,
            html='<!DOCTYPE html><html><a href="javascript&#58;alert(1)">x</a></html>',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._last_game("scripter"))
        self.assertFalse(validate_html_document(
            '<!DOCTYPE html><html><a href="javascript&#58;alert(1)">x</a></html>'
        )["ok"])

    def test_i16_publish_moves_pointer_and_does_not_rewrite_old_vn(self):
        self._create_user("pointer")
        client = self._login("pointer")
        self._create_game(
            client,
            "Pointer Game",
            action="publish",
            attested=True,
            html="<!DOCTYPE html><html><body>v1-unique-marker</body></html>",
        )
        game = self._last_game("pointer")
        v1 = self.storage / "games" / game["public_id"] / "v1" / "index.html"
        v1_bytes = v1.read_bytes()
        replaced = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "replace_code",
                "title": "Pointer Game",
                "licence_id": str(self._licence_id()),
                "ownership_attested": "1",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html><body>v2-unique-marker</body></html>",
                "changelog": "v2",
            },
            client=client,
            content_type="multipart/form-data",
        )
        self.assertEqual(replaced.status_code, 302)
        self.assertEqual(v1.read_bytes(), v1_bytes)
        self.assertIn(b"v1-unique-marker", v1.read_bytes())
        v2 = self.storage / "games" / game["public_id"] / "v2" / "index.html"
        self.assertTrue(v2.is_file())
        self.assertIn(b"v2-unique-marker", v2.read_bytes())
        from app.db import fetchone, get_db

        with get_db() as db:
            row = fetchone(db, "SELECT current_version FROM games WHERE id = ?", (game["id"],))
        self.assertEqual(row["current_version"], 2)

    def test_i17_public_game_is_a_complete_version_tree(self):
        self._create_user("complete")
        client = self._login("complete")
        self._create_game(client, "Complete Tree", action="publish", attested=True)
        game = self._last_game("complete")
        version_dir = self.storage / "games" / game["public_id"] / "v1"
        self.assertTrue((version_dir / "index.html").is_file())
        frame = self.app.test_client().get(f"/play-frame/{game['slug']}")
        self.assertEqual(frame.status_code, 200)
        self.assertIn("<html", frame.get_data(as_text=True).lower())

    def test_i18_non_published_statuses_are_not_public_play_frame(self):
        from app.db import execute, get_db
        from app.services.security import iso

        self._create_user("statususer")
        client = self._login("statususer")
        self._create_game(client, "Status Game", action="publish", attested=True)
        game = self._last_game("statususer")
        for status in ("draft", "unpublished", "archived", "quarantined", "pending_review"):
            with self.subTest(status=status):
                with get_db() as db:
                    execute(
                        db,
                        "UPDATE games SET status = ?, updated_at = ? WHERE id = ?",
                        (status, iso(), game["id"]),
                    )
                frame = self.app.test_client().get(f"/play-frame/{game['slug']}")
                self.assertEqual(frame.status_code, 404)
                self.assertEqual(frame.get_data(as_text=True), "Player resource unavailable.")
                self.assertNotIn("Set-Cookie", frame.headers)

    def test_i21_play_frame_and_assets_do_not_touch_portal_session(self):
        self._create_user("sessionuser")
        owner = self._login("sessionuser")
        self._create_game(owner, "Session Game", action="publish", attested=True)
        game = self._last_game("sessionuser")
        cookie_name = self.app.config["SESSION_COOKIE_NAME"]
        self.assertEqual(owner.get("/dashboard").status_code, 200)
        frame = owner.get(f"/play-frame/{game['slug']}")
        self.assertEqual(frame.status_code, 200)
        self.assertNotIn("Set-Cookie", frame.headers)
        asset = owner.get(f"/game-asset/{game['slug']}/index.html")
        self.assertNotIn("Set-Cookie", asset.headers)
        self.assertEqual(owner.get("/dashboard").status_code, 200)
        self.assertTrue(cookie_name)

    def test_i22_html_asset_is_415_and_svg_has_script_src_none(self):
        self._create_user("assetuser")
        client = self._login("assetuser")
        html = (
            "<!DOCTYPE html><html><head></head><body>"
            "<a href='extra.html'>x</a><img src='icon.svg'>"
            "</body></html>"
        )
        created = self._create_game(client, "Asset Game", action="publish", attested=True, html=html)
        self.assertEqual(created.status_code, 302)
        game = self._last_game("assetuser")
        version_dir = self.storage / "games" / game["public_id"] / "v1"
        (version_dir / "extra.html").write_text("<html>two</html>", encoding="utf-8")
        (version_dir / "icon.svg").write_text(
            "<svg xmlns='http://www.w3.org/2000/svg'><text>x</text></svg>",
            encoding="utf-8",
        )
        html_response = self.app.test_client().get(f"/game-asset/{game['slug']}/extra.html")
        self.addCleanup(html_response.close)
        self.assertEqual(html_response.status_code, 415)
        svg_response = self.app.test_client().get(f"/game-asset/{game['slug']}/icon.svg")
        self.addCleanup(svg_response.close)
        self.assertEqual(svg_response.status_code, 200)
        self.assertIn("script-src 'none'", svg_response.headers.get("Content-Security-Policy", ""))

    def test_i23_draft_bootstrap_stays_on_portal_and_token_never_reaches_js(self):
        self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
        self._create_user("draftowner")
        owner = self._login("draftowner")
        self._create_game(owner, "Draft Stay", action="draft")
        game = self._last_game("draftowner")
        play_page = owner.get(f"/games/{game['slug']}/play")
        self.assertEqual(play_page.status_code, 200)
        match = re.search(r'<iframe[^>]+src="([^"]+)"', play_page.get_data(as_text=True), re.S)
        self.assertIsNotNone(match)
        bootstrap_url = html_module.unescape(match.group(1))
        parsed = urlsplit(bootstrap_url)
        self.assertEqual(parsed.netloc, "")
        self.assertIn("/player-preview/", parsed.path)
        bootstrap_token = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        bootstrap = owner.get(parsed.path, follow_redirects=False)
        self.assertEqual(bootstrap.status_code, 302)
        preview_path = urlsplit(bootstrap.headers["Location"]).path
        self.assertIn("/_preview_session/", preview_path)
        self.assertNotIn(bootstrap_token, preview_path)
        frame = owner.get(preview_path)
        self.assertEqual(frame.status_code, 200)
        self.assertNotIn(bootstrap_token, frame.get_data(as_text=True))

    def test_i24_preview_handle_and_cookie_bind_identity_fields(self):
        from app.services.player_security import (
            issue_preview_session,
            preview_handle_allows,
            preview_session_allows,
        )

        self._create_user("bindowner")
        owner = self._login("bindowner")
        self._create_game(owner, "Bind Draft", action="draft")
        game = self._last_game("bindowner")
        with owner.session_transaction():
            pass
        with self.app.test_request_context("/"):
            from flask import g, session
            from app.db import fetchone, get_db

            with get_db() as db:
                user = fetchone(db, "SELECT * FROM users WHERE username = ?", ("bindowner",))
            g.user = dict(user)
            session["uid"] = user["id"]
            handle, cookie = issue_preview_session(game)
            self.assertTrue(handle)
            self.assertTrue(cookie)
            self.assertTrue(preview_handle_allows(handle, game))
            self.assertTrue(preview_session_allows(cookie, handle, game))
            mutated = dict(game)
            mutated["slug"] = "other-slug"
            self.assertFalse(preview_handle_allows(handle, mutated))
            mutated_status = dict(game)
            mutated_status["status"] = "published"
            self.assertFalse(preview_handle_allows(handle, mutated_status))
            mutated_owner = dict(game)
            mutated_owner["owner_id"] = int(game["owner_id"]) + 99
            self.assertFalse(preview_handle_allows(handle, mutated_owner))
            mutated_version = dict(game)
            mutated_version["current_version"] = int(game["current_version"] or 1) + 1
            self.assertFalse(preview_handle_allows(handle, mutated_version))

    def test_i25_player_base_url_must_be_a_different_origin(self):
        from app.services.player_security import player_base_url

        with self.app.app_context():
            self.app.config["PLAYER_BASE_URL"] = ""
            self.assertEqual(player_base_url(), "")
            self.app.config["PLAYER_BASE_URL"] = "https://classboardgames.com"
            with self.assertRaises(RuntimeError):
                player_base_url()
            self.app.config["PLAYER_BASE_URL"] = "https://classboardgames.com:443/player"
            with self.assertRaises(RuntimeError):
                player_base_url()
            self.app.config["PLAYER_BASE_URL"] = "https://play.classboardgames.com"
            self.assertEqual(player_base_url(), "https://play.classboardgames.com")
        self.app.config["PLAYER_BASE_URL"] = ""

    def test_i28_session_cookies_are_host_only_httponly_samesite_lax(self):
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(self.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertIsNone(self.app.config["SESSION_COOKIE_DOMAIN"])
        self.assertEqual(self.app.config["SESSION_COOKIE_PATH"], "/")
        response = self.client.get("/login")
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Domain=", cookie)


class ThumbnailTrustTests(unittest.TestCase):
    def test_thumbnail_trusts_magic_bytes_not_client_content_type(self):
        html_named_png = validate_thumbnail(b"<!doctype html><html></html>", "card.png")
        self.assertFalse(html_named_png["ok"])
        png_named_exe = validate_thumbnail(PNG_1X1, "card.exe")
        self.assertTrue(png_named_exe["ok"])
        self.assertEqual(png_named_exe["ext"], ".png")


class MutationReattackTests(unittest.TestCase):
    """Re-attack original PoCs plus encoding/layer/order/split mutations."""

    def test_zip64_sentinel_mutations_still_fail_closed(self):
        base = bytearray(_zip_bytes([("index.html", "<!doctype html><html></html>")]))
        eocd = _eocd_offset(bytes(base))
        mutations = {
            "both_entry_counts_ffff": ((("<H", eocd + 8, 0xFFFF), ("<H", eocd + 10, 0xFFFF)), "ZIP64"),
            "central_size_ffffffff": ((("<I", eocd + 12, 0xFFFFFFFF),), "ZIP64"),
            "central_offset_ffffffff": ((("<I", eocd + 16, 0xFFFFFFFF),), "ZIP64"),
            "mismatched_entry_counts": ((("<H", eocd + 10, 0xFFFF),), "Multi-disk"),
        }
        for label, (patches, needle) in mutations.items():
            with self.subTest(label=label):
                patched = bytearray(base)
                for fmt, offset, value in patches:
                    struct.pack_into(fmt, patched, offset, value)
                result = validate_zip_bytes(bytes(patched))
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(needle in item for item in result["errors"]),
                    result["errors"],
                )

    def test_r2_backend_case_and_whitespace_mutations_fail_closed(self):
        for backend in ("r2", "R2", " r2", "local,r2", "cloudflare-r2", "s3", "queue"):
            with self.subTest(backend=backend):
                completed = _config_subprocess("from app import config", STORAGE_BACKEND=backend)
                self.assertEqual(completed.returncode, 2, completed.stderr)
        blank = _config_subprocess(
            "from app import config; print(config.STORAGE_BACKEND)",
            STORAGE_BACKEND="",
        )
        self.assertEqual(blank.returncode, 0, blank.stderr)
        self.assertEqual(blank.stdout.strip(), "local")

    def test_worker_preview_path_encoding_mutations_are_denied_in_source(self):
        text = FIXTURE_WORKER.read_text(encoding="utf-8")
        self.assertIn("_preview_session", text)
        self.assertNotIn("/_preview/", text)
        self.assertIn("UNSAFE_PATH_ENCODING", text)
        self.assertIn("|2e|2f|5c|", text)
        self.assertIn("FRAME_ROUTE", text)
        self.assertIn("ASSET_ROUTE", text)
        self.assertIn("decodedAssetMatch[1]", text)

    def test_child_src_none_survives_worker_csp_overwrite(self):
        from flask import Flask

        app = Flask("w2l-child-src")
        app.config["PUBLIC_BASE_URL"] = "https://classboardgames.com/upload"
        app.config["PLAYER_FRAME_ANCESTORS"] = ""
        with app.app_context():
            flask_csp = _game_document_csp(allow_remote_https=True)
        self.assertIn("child-src 'none'", flask_csp)
        worker = FIXTURE_WORKER.read_text(encoding="utf-8")
        csp_fn = worker.split("function playerCsp", 1)[1].split("function securityHeaders", 1)[0]
        self.assertIn("child-src 'none'", csp_fn)
        self.assertIn("worker-src 'self' blob:", csp_fn)
        self.assertIn("frame-src 'none'", csp_fn)
        self.assertNotIn("allow-same-origin", csp_fn)
        self.assertGreaterEqual(worker.count("child-src 'none'"), 3)
        self.assertEqual(
            hashlib.sha256(FIXTURE_WORKER.read_bytes()).hexdigest(),
            hashlib.sha256(DEPLOYABLE_WORKER.read_bytes()).hexdigest(),
        )


if __name__ == "__main__":
    unittest.main()
