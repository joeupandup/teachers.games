"""WAVE-2 LOOP-2 ROUND-3 Lane K: mutation contracts for lying round-2 tests.

CBG-SEC-178..182. These assertions must go red when the named round-2
protection is deleted or when an r2 test is rolled back to the oracle that
stayed green in LOOP-1 (hash-only Worker pin, TypeError-catch CSRF, 308 HEAD
not-3xx, ZIP either-layer size lie, mixed-case public_id via regex alone).
"""
from __future__ import annotations

import inspect
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-r3k-secret-key-32c")

from tests.test_security_gauntlet_r2a import (  # noqa: E402
    SIZE_MISMATCH_NEEDLE,
    _deflate_prefix_lie,
    _stored_prefix_lie,
)
from tests.test_security_gauntlet_w2a_archive import _closed  # noqa: E402
from tests.test_security_gauntlet_w2i_worker import (  # noqa: E402
    REVIEWED_PLAYER_WORKER_SHA256,
    assert_reviewed_worker_pair,
    sha256_file,
)


R2A = ROOT / "tests/test_security_gauntlet_r2a.py"
R2C = ROOT / "tests/test_security_gauntlet_r2c.py"
R2E = ROOT / "tests/test_security_gauntlet_r2e.py"
R2F = ROOT / "tests/test_security_gauntlet_r2f.py"
R2I = ROOT / "tests/test_security_gauntlet_r2i.py"
FIXTURE_WORKER = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
DEPLOYABLE_WORKER = ROOT.parent / "cloudflare/player-worker.js"
FACTORY = ROOT / "app/factory.py"
CSRF_PY = ROOT / "app/services/csrf.py"
API_PLAY = ROOT / "app/routes/api_play.py"
GAME_VALIDATE = ROOT / "app/services/game_validate.py"
STORAGE_PATHS = ROOT / "app/storage_paths.py"


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r3k.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-r3k-secret-key-32c",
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
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _parse_csp(header: str) -> dict:
    parsed = {}
    for part in (header or "").split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, rest = part.partition(" ")
        parsed[name.lower()] = rest.strip()
    return parsed


def _block(source: str, def_name: str) -> str:
    marker = f"def {def_name}"
    if marker not in source:
        raise AssertionError(f"missing {def_name}")
    return source.split(marker, 1)[1].split("\n    def ", 1)[0]


class CbgSec178WorkerPinInodeTests(unittest.TestCase):
    """r2c hash-only lockstep stayed green on a fixture↔deployable hardlink."""

    def test_live_pair_matches_pin_on_distinct_inodes(self):
        assert_reviewed_worker_pair(
            FIXTURE_WORKER, DEPLOYABLE_WORKER, REVIEWED_PLAYER_WORKER_SHA256
        )
        self.assertNotEqual(FIXTURE_WORKER.stat().st_ino, DEPLOYABLE_WORKER.stat().st_ino)
        self.assertEqual(sha256_file(FIXTURE_WORKER), REVIEWED_PLAYER_WORKER_SHA256)

    def test_r2c_lockstep_uses_inode_aware_helper_not_hash_equality(self):
        source = R2C.read_text(encoding="utf-8")
        self.assertIn("assert_reviewed_worker_pair", source)
        block = _block(source, "test_fixture_and_deployable_still_match_reviewed_digest")
        self.assertIn("assert_reviewed_worker_pair", block)
        self.assertNotIn("hashlib.sha256(FIXTURE_WORKER.read_bytes())", block)

    def test_r2i_live_pair_still_uses_the_helper(self):
        source = R2I.read_text(encoding="utf-8")
        block = _block(source, "test_deployable_and_fixture_still_match_the_reviewed_pin")
        self.assertIn("assert_reviewed_worker_pair", block)

    def test_hardlinked_copies_are_rejected_even_when_bytes_match_the_pin(self):
        original = DEPLOYABLE_WORKER.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "fixture.js"
            deployable = Path(tmp) / "deployable.js"
            fixture.write_bytes(original)
            try:
                os.link(fixture, deployable)
            except OSError as error:
                raise unittest.SkipTest(f"hardlink unavailable: {error}") from error
            self.assertEqual(sha256_file(fixture), REVIEWED_PLAYER_WORKER_SHA256)
            with self.assertRaises(AssertionError) as raised:
                assert_reviewed_worker_pair(
                    fixture, deployable, REVIEWED_PLAYER_WORKER_SHA256
                )
            self.assertIn("inode", str(raised.exception).lower())


class CbgSec179CsrfUtf8OracleTests(unittest.TestCase):
    """r2e HTTP 400 stayed green after str compare_digest + TypeError catch."""

    def test_product_encodes_utf8_then_compare_digest(self):
        from app.services.csrf import _tokens_match

        src = inspect.getsource(_tokens_match)
        self.assertTrue(
            '.encode("utf-8")' in src or '.encode("ascii")' in src,
            src,
        )
        self.assertIn("compare_digest(left, right)", src)
        self.assertNotIn("compare_digest(expected, provided)", src)
        self.assertNotRegex(src, r"except\s+\(?TypeError")
        csrf_src = CSRF_PY.read_text(encoding="utf-8")
        self.assertTrue(
            '.encode("utf-8")' in csrf_src or '.encode("ascii")' in csrf_src,
            csrf_src,
        )

    def test_r2e_pins_utf8_bytes_not_only_http_400(self):
        source = R2E.read_text(encoding="utf-8")
        self.assertIn("test_csrf_utf8_encode_is_the_compare_path_not_str_digest", source)
        block = _block(source, "test_csrf_utf8_encode_is_the_compare_path_not_str_digest")
        self.assertTrue(
            '.encode("utf-8")' in block or '.encode("ascii")' in block,
            block,
        )
        self.assertIn("TypeError", block)
        non_ascii = _block(
            source, "test_non_ascii_csrf_is_400_not_500_and_does_not_leak_secret"
        )
        self.assertIn("display_name", non_ascii)

    def test_non_ascii_tokens_are_false_without_typeerror(self):
        from app.services.csrf import _tokens_match

        self.assertTrue(_tokens_match("token-urlsafe", "token-urlsafe"))
        for provided in (
            "\ufefftoken-urlsafe",
            "\u202etoken-urlsafe",
            "token-urlsafeé",
            "token-urlsafe😀",
            "token-urlsafe\u00ff",
        ):
            with self.subTest(provided=provided):
                try:
                    matched = _tokens_match("token-urlsafe", provided)
                except TypeError:
                    self.fail("CSRF compare raised TypeError on non-ASCII")
                self.assertFalse(matched)

    def test_bom_csrf_on_login_is_400_not_500(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        _fresh_env(self._tmp.name)
        from app import create_app

        app = create_app()
        client = app.test_client()
        page = client.get("/login")
        page.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        response = client.post(
            "/login",
            data={"login": "nobody", "password": "x", "csrf_token": "\ufeff" + token},
        )
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("TypeError", body)
        self.assertNotIn(app.config["SECRET_KEY"], body)
        response.close()


class CbgSec180PlayFrame308OracleTests(unittest.TestCase):
    """r2c HEAD allowed 200; 3xx collapse was untested once merge_slashes=False."""

    def test_product_collapses_player_3xx_and_disables_merge_slashes(self):
        api = API_PLAY.read_text(encoding="utf-8")
        self.assertIn("300 <= resp.status_code < 400", api)
        self.assertIn("resp.status_code = 404", api)
        self.assertIn("Player resource unavailable.", api)
        factory = FACTORY.read_text(encoding="utf-8")
        self.assertIn("merge_slashes = False", factory)

    def test_r2c_requires_404_not_merely_not_3xx_and_pins_collapse(self):
        source = R2C.read_text(encoding="utf-8")
        head = _block(source, "test_head_double_slash_is_also_fail_closed")
        self.assertIn("status_code, 404", head)
        self.assertIn("200", head)
        get = _block(source, "test_double_slash_play_frame_is_not_unsandboxed_html")
        self.assertIn("status=404", get)
        self.assertIn("test_078_collapse_is_pinned_even_when_merge_slashes_is_off", source)
        pin = _block(source, "test_078_collapse_is_pinned_even_when_merge_slashes_is_off")
        self.assertIn("300 <= resp.status_code < 400", pin)
        self.assertIn("merge_slashes = False", pin)

    def test_double_slash_play_frame_is_404_plaintext_not_200_or_308(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        _fresh_env(self._tmp.name)
        from app import create_app

        app = create_app()
        self.assertIs(app.url_map.merge_slashes, False)
        client = app.test_client()
        for method, path in (
            ("GET", "/play-frame//r3k-missing"),
            ("HEAD", "/play-frame//r3k-missing"),
            ("GET", "/play-frame///r3k-missing"),
            ("GET", "/game-asset/r3k-missing//game.js"),
        ):
            with self.subTest(method=method, path=path):
                response = client.open(path, method=method)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn(response.status_code, {200, 301, 302, 303, 307, 308})
                self.assertFalse(response.headers.get("Location"))
                self.assertNotIn("Set-Cookie", response.headers)
                parsed = _parse_csp(response.headers.get("Content-Security-Policy", ""))
                self.assertEqual(parsed.get("child-src"), "'none'")
                if method == "GET":
                    self.assertEqual(response.get_data(), b"Player resource unavailable.")
                    self.assertNotIn(b"Redirecting", response.data)
                response.close()


class CbgSec181ZipFileSizeTailOracleTests(unittest.TestCase):
    """Stored size-lie stayed green if either STORED equality or extra-byte read remained."""

    def test_product_has_both_size_layers(self):
        from app.services import game_validate as gv

        reader = inspect.getsource(gv._read_inspected_member)
        self.assertIn("file_size + 1", reader)
        self.assertIn("_left", reader)
        self.assertIn("_compress_left", reader)
        validate = inspect.getsource(gv.validate_zip_bytes)
        self.assertIn("compress_size != info.file_size", validate)
        extract = inspect.getsource(gv.extract_zip_to)
        self.assertIn("_read_inspected_member", extract)
        gv_src = GAME_VALIDATE.read_text(encoding="utf-8")
        self.assertIn("member._left = info.file_size + 1", gv_src)

    def test_r2a_pins_both_layers_and_deflate_size_metadata(self):
        source = R2A.read_text(encoding="utf-8")
        self.assertIn("test_size_lie_product_has_both_reader_and_stored_equality", source)
        both = _block(source, "test_size_lie_product_has_both_reader_and_stored_equality")
        self.assertIn("file_size + 1", both)
        self.assertIn("compress_size != info.file_size", both)
        deflate = _block(source, "test_deflate_claimed_size_hides_rejected_network_js")
        self.assertIn("SIZE_MISMATCH_NEEDLE", deflate)

    def test_stored_and_deflate_prefix_lies_are_rejected_as_size_metadata(self):
        stored = _closed(_stored_prefix_lie())
        self.assertFalse(stored["ok"], stored)
        self.assertTrue(
            any(
                SIZE_MISMATCH_NEEDLE in item.lower() or "read safely" in item.lower()
                for item in stored["errors"]
            ),
            stored["errors"],
        )
        deflate = _closed(_deflate_prefix_lie())
        self.assertFalse(deflate["ok"], deflate)
        self.assertTrue(
            any(
                SIZE_MISMATCH_NEEDLE in item.lower() or "read safely" in item.lower()
                for item in deflate["errors"]
            ),
            deflate["errors"],
        )


class CbgSec182MixedCasePublicIdOracleTests(unittest.TestCase):
    """CafeBabe samples fail the lowercase regex even without text != text.lower()."""

    def test_product_rejects_mixed_case_via_lower_and_case_sensitive_regex(self):
        from app.storage_paths import StoragePathError, _PUBLIC_ID_RE, safe_public_id

        src = inspect.getsource(safe_public_id)
        self.assertIn("text != text.lower()", src)
        self.assertFalse(bool(_PUBLIC_ID_RE.flags & re.IGNORECASE))
        self.assertEqual(_PUBLIC_ID_RE.pattern, r"^[a-z0-9][a-z0-9_-]{0,127}$")
        self.assertIsNone(_PUBLIC_ID_RE.fullmatch("CafeBabe00000001"))
        self.assertIsNotNone(_PUBLIC_ID_RE.fullmatch("cafebabe00000001"))
        for public_id in (
            "CafeBabe00000001",
            "DEADBEEF00000002",
            "Real-Colour-Rush",
            "Game_Alice_0001",
        ):
            with self.subTest(public_id=public_id):
                with self.assertRaises(StoragePathError):
                    safe_public_id(public_id)
        self.assertEqual(safe_public_id("cafebabe00000001"), "cafebabe00000001")

    def test_r2f_pins_lower_regex_flags_and_both_dirent_layers(self):
        source = R2F.read_text(encoding="utf-8")
        self.assertIn(
            "test_mixed_case_guard_is_lower_and_case_sensitive_regex_and_dirent",
            source,
        )
        block = _block(
            source, "test_mixed_case_guard_is_lower_and_case_sensitive_regex_and_dirent"
        )
        self.assertIn("text != text.lower()", block)
        self.assertIn("IGNORECASE", block)
        self.assertIn("_reject_casefold_collision", block)
        self.assertIn("_require_exact_dirent", block)

    def test_casefold_sibling_and_kind_dir_source_keep_both_dirent_checks(self):
        from app.storage_paths import StoragePathError, game_dir, kind_dir

        kind = inspect.getsource(kind_dir)
        self.assertIn("_reject_casefold_collision", kind)
        self.assertIn("_require_exact_dirent", kind)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "games").mkdir()
            planted = root / "games" / "CafeBabe00000095"
            planted.mkdir()
            (planted / "marker").write_text("A", encoding="utf-8")
            with self.assertRaises(StoragePathError):
                game_dir("cafebabe00000095", root=root)
            self.assertEqual((planted / "marker").read_text(encoding="utf-8"), "A")


if __name__ == "__main__":
    unittest.main()
