"""Wave-2 Round-3 Lane L: doc/invariants machine checks (CBG-SEC-183–187).

Seeds (round-2 leftovers, not a re-report of 063–067 or 123–127):
1. New round-2 product controls never numbered: lowercase public_id,
   ZIP ``file_size + 1`` extra-byte read, player ``//`` 3xx collapse, CSRF UTF-8 bytes
2. Doc drift after parallel round-2 edits
3. findings/ completeness for CBG-SEC-068–127

Markdown string presence is never the only proof that an invariant holds.
"""
from __future__ import annotations

import inspect
import io
import os
import re
import secrets
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
from tests.security_workspace import AUDIT_ROOT, WORKSPACE
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "r3l-invariants-secret-key-32chars!")

from tests.test_security_gauntlet_r2a import (  # noqa: E402
    _deflate_prefix_lie,
    _stored_prefix_lie,
)
from tests.test_security_gauntlet_r2l import (  # noqa: E402
    AUDIT_DOCS,
    FINDINGS_DIR,
    INVARIANTS_PATH,
    R2L_INVARIANT_TO_TESTS,
    _collect_test_names,
    _finding_path,
    _fresh_env,
    _parse_numbered_invariants,
)
from tests.test_security_gauntlet_w2a_archive import HTML, _closed, _zip_bytes  # noqa: E402
from tests.test_security_gauntlet_w2l_invariants import (  # noqa: E402
    INVARIANT_TO_TESTS as W2L_INVARIANT_TO_TESTS,
)


ROUND3_LANE_L_IDS = (183, 184, 185, 186, 187)
REQUIRED_FINDING_IDS = tuple(range(68, 128)) + ROUND3_LANE_L_IDS

R3L_INVARIANT_TO_TESTS = {
    36: (
        "LowercasePublicIdInvariantTests.test_i36_public_id_is_lowercase_and_rejects_casefold_siblings",
    ),
    37: (
        "ExtraByteZipReadInvariantTests.test_i37_member_read_uses_file_size_plus_one",
    ),
    38: (
        "PlayerMergeSlashInvariantTests.test_i38_player_double_slash_is_locked_down_404",
    ),
    39: (
        "CsrfBytesInvariantTests.test_i39_csrf_compare_uses_utf8_bytes",
    ),
}

HANDOFF_PATH = ROOT / "docs" / "HANDOFF_V3.md"
BASELINE_PATH = ROOT / "docs" / "SECURITY_BASELINE.md"
AGENT_HANDOFF_PATH = AUDIT_ROOT / "AGENT_HANDOFF.md"
HYPOTHESES_PATH = AUDIT_ROOT / "HYPOTHESES.md"

CLOSED_STATUSES = ("NOT USED", "ACCEPTED RESIDUAL", "CLOSED")


def _parse_csp(header: str):
    parsed = {}
    for part in (header or "").split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, rest = part.partition(" ")
        parsed[name.lower()] = rest.strip()
    return parsed


class FindingsFileCoverageTests(unittest.TestCase):
    """CBG-SEC-183: every reserved round-2 ID 068–127 has a findings writeup."""

    def test_findings_068_through_127_have_files(self):
        missing = [n for n in range(68, 128) if not _finding_path(n).is_file()]
        self.assertEqual(missing, [], f"missing findings writeups: {missing}")

    def test_round3_lane_l_finding_ids_have_files(self):
        missing = [n for n in ROUND3_LANE_L_IDS if not _finding_path(n).is_file()]
        self.assertEqual(missing, [], f"missing round-3 findings: {missing}")

    def test_each_required_finding_has_status_severity_and_id(self):
        for number in REQUIRED_FINDING_IDS:
            path = _finding_path(number)
            with self.subTest(number=number):
                self.assertTrue(path.is_file(), path)
                text = path.read_text(encoding="utf-8")
                self.assertIn(f"CBG-SEC-{number:03d}", text)
                self.assertRegex(text, r"-\s+\*\*Severity:\*\*")
                self.assertRegex(text, r"-\s+\*\*Status:\*\*")
                self.assertTrue(
                    re.search(r"-\s+\*\*Status:\*\*\s+\S+", text),
                    f"{path} status is empty",
                )

    def test_fixed_findings_name_a_regression_test_or_closed_status(self):
        for number in REQUIRED_FINDING_IDS:
            path = _finding_path(number)
            text = path.read_text(encoding="utf-8")
            status_match = re.search(r"-\s+\*\*Status:\*\*\s+(.+)", text)
            self.assertIsNotNone(status_match, path)
            status = status_match.group(1)
            if any(token in status for token in CLOSED_STATUSES):
                continue
            self.assertTrue(
                "Regression" in text or "regression" in text or "Verifying test" in text,
                f"{path} FIXED writeup must name a regression test",
            )


class NumberedInvariantCoverageTests(unittest.TestCase):
    def test_every_stated_invariant_has_a_real_function_check(self):
        numbers = _parse_numbered_invariants(INVARIANTS_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(max(numbers), 39)
        self.assertEqual(numbers, list(range(1, max(numbers) + 1)), numbers)
        mapping = dict(W2L_INVARIANT_TO_TESTS)
        mapping.update(R2L_INVARIANT_TO_TESTS)
        mapping.update(R3L_INVARIANT_TO_TESTS)
        self.assertEqual(set(mapping), set(numbers), "mapped tests != numbered invariants")
        self.assertEqual(set(R3L_INVARIANT_TO_TESTS), {36, 37, 38, 39})

        import tests.test_security_gauntlet_r2l as r2l
        import tests.test_security_gauntlet_r3l as r3l
        import tests.test_security_gauntlet_w2l_invariants as w2l

        found = _collect_test_names(r2l) | _collect_test_names(w2l) | _collect_test_names(r3l)
        missing = []
        for number, names in mapping.items():
            for name in names:
                if name not in found:
                    missing.append((number, name))
        self.assertEqual(missing, [], f"mapped tests missing from suite: {missing}")


class LowercasePublicIdInvariantTests(unittest.TestCase):
    """Invariant 36 — lowercase public_id / APFS casefold jail (Lane F 095)."""

    def test_i36_public_id_is_lowercase_and_rejects_casefold_siblings(self):
        from app.storage_paths import (
            StoragePathError,
            _PUBLIC_ID_RE,
            game_dir,
            kind_dir,
            safe_public_id,
        )

        source = inspect.getsource(safe_public_id)
        self.assertIn("text.lower()", source)
        self.assertIn("_PUBLIC_ID_RE", source)
        kind_src = inspect.getsource(kind_dir)
        self.assertIn("_reject_casefold_collision", kind_src)
        self.assertEqual(_PUBLIC_ID_RE.pattern, r"^[a-z0-9][a-z0-9_-]{0,127}$")

        lower = "cafebabe00000036"
        self.assertEqual(safe_public_id(lower), lower)
        self.assertEqual(safe_public_id("real-colour-rush"), "real-colour-rush")
        self.assertEqual(safe_public_id("game_alice_0001"), "game_alice_0001")

        for public_id in (
            "CafeBabe00000036",
            "CAFEBABE00000036",
            "Real-Colour-Rush",
            "DEADBEEF00000002",
            "Game_Alice_0001",
        ):
            with self.subTest(public_id=public_id):
                with self.assertRaises(StoragePathError):
                    safe_public_id(public_id)
                with self.assertRaises(StoragePathError):
                    game_dir(public_id)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "games").mkdir()
            planted = root / "games" / "CafeBabe00000036"
            planted.mkdir()
            (planted / "marker").write_text("A", encoding="utf-8")
            with self.assertRaises(StoragePathError):
                game_dir("cafebabe00000036", root=root)
            self.assertEqual((planted / "marker").read_text(encoding="utf-8"), "A")
            allowed = game_dir("cafebabe00000037", root=root)
            self.assertEqual(allowed, (root / "games" / "cafebabe00000037").resolve())


class ExtraByteZipReadInvariantTests(unittest.TestCase):
    """Invariant 37 — claimed file_size cannot hide an uninspected tail (Lane A 068)."""

    def test_i37_member_read_uses_file_size_plus_one(self):
        from app.services.game_validate import (
            _read_inspected_member,
            extract_zip_to,
            validate_zip_bytes,
        )

        reader_src = inspect.getsource(_read_inspected_member)
        self.assertIn("file_size + 1", reader_src)
        self.assertIn("_left", reader_src)
        validate_src = inspect.getsource(validate_zip_bytes)
        self.assertIn("_read_inspected_member", validate_src)
        self.assertIn("compress_size != info.file_size", validate_src)
        extract_src = inspect.getsource(extract_zip_to)
        self.assertIn("_read_inspected_member", extract_src)

        stored = _closed(_stored_prefix_lie())
        self.assertFalse(stored["ok"], stored)
        self.assertTrue(
            any(
                "size metadata" in item.lower() or "read safely" in item.lower()
                for item in stored["errors"]
            ),
            stored["errors"],
        )
        deflate = _closed(_deflate_prefix_lie())
        self.assertFalse(deflate["ok"], deflate)

        honest = _zip_bytes(
            [("index.html", HTML), ("game.js", b"window.SAFE=1;")],
        )
        honest_result = _closed(honest)
        self.assertTrue(honest_result["ok"], honest_result)

        with zipfile.ZipFile(io.BytesIO(honest)) as zf:
            info = zf.getinfo("index.html")
            payload = _read_inspected_member(zf, info)
        self.assertEqual(payload, HTML)

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "v1"
            extract_zip_to(honest, dest)
            self.assertEqual((dest / "index.html").read_bytes(), HTML)
            lie_dest = Path(tmp) / "lie"
            with self.assertRaises(ValueError):
                extract_zip_to(_stored_prefix_lie(), lie_dest)
            self.assertFalse(any(lie_dest.rglob("*.js")) if lie_dest.exists() else False)


class PlayerMergeSlashInvariantTests(unittest.TestCase):
    """Invariant 38 — player ``//`` is 404 plaintext, not unsandboxed 308 HTML (Lane C 078)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config as app_config
        from app.db import execute, fetchone, get_db
        from app.services.security import hash_password, iso

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.storage = Path(app_config.STORAGE)
        now = iso()
        public_id = secrets.token_hex(8)
        game_dir = cls.storage / "games" / public_id / "v1"
        game_dir.mkdir(parents=True, exist_ok=True)
        (game_dir / "index.html").write_text(
            "<!doctype html><html><body>R3L-LIVE</body></html>",
            encoding="utf-8",
        )
        (game_dir / "game.js").write_text("window.r3l=1", encoding="utf-8")
        with get_db() as db:
            execute(
                db,
                """INSERT INTO users(username,email,password_hash,display_name,role,status,
                   email_verified_at,auth_version,created_at,updated_at)
                   VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                (
                    "r3lplayer",
                    "r3lplayer@example.test",
                    hash_password("SecurePass!23"),
                    "r3lplayer",
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", ("r3lplayer",))
            licence = fetchone(db, "SELECT id FROM licences WHERE is_default = 1 LIMIT 1")
            execute(
                db,
                """INSERT INTO games(public_id,slug,owner_id,title,summary,description,status,
                   licence_id,ingest_path,ownership_attested,current_version,published_at,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?, 'static_zip',1,1,?,?,?)""",
                (
                    public_id,
                    "r3l-pub",
                    owner["id"],
                    "r3l-pub",
                    "r3l",
                    "r3l",
                    "published",
                    licence["id"],
                    now,
                    now,
                    now,
                ),
            )
            game = fetchone(db, "SELECT id FROM games WHERE slug = ?", ("r3l-pub",))
            execute(
                db,
                """INSERT INTO game_versions(game_id,version_number,changelog,html_path,
                   playable_entry,file_count,byte_size,validation_json,created_at,created_by)
                   VALUES (?,1,'initial',?,'index.html',2,80,'{}',?,?)""",
                (
                    game["id"],
                    (game_dir / "index.html").relative_to(cls.storage).as_posix(),
                    now,
                    owner["id"],
                ),
            )
        cls.public_id = public_id

    @classmethod
    def tearDownClass(cls):
        cls.app = None
        cls._tmp.cleanup()
        for mod in list(sys.modules):
            if mod == "app" or mod.startswith("app."):
                del sys.modules[mod]

    def _assert_player_error(self, response):
        self.assertGreaterEqual(response.status_code, 400)
        self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
        self.assertEqual(response.get_data(), b"Player resource unavailable.")
        self.assertIn("text/plain", response.content_type)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertFalse(response.headers.get("Location"))
        self.assertNotIn(b"Redirecting", response.data)
        self.assertNotIn(b"R3L-LIVE", response.data)
        header = response.headers.get("Content-Security-Policy", "")
        parsed = _parse_csp(header)
        self.assertEqual(parsed.get("child-src"), "'none'")
        self.assertEqual(parsed.get("frame-ancestors"), "'none'")
        self.assertEqual(parsed.get("default-src"), "'none'")
        self.assertNotIn("allow-same-origin", header)

    def test_i38_player_double_slash_is_locked_down_404(self):
        from app.routes.api_play import (
            PLAYER_ERROR_CSP,
            _final_player_headers,
            player_surface_kind,
        )

        hook_src = inspect.getsource(_final_player_headers)
        self.assertIn("300 <= resp.status_code < 400", hook_src)
        self.assertIn("Player resource unavailable.", hook_src)
        self.assertIn("Location", hook_src)
        self.assertIn("child-src 'none'", PLAYER_ERROR_CSP)
        self.assertEqual(player_surface_kind("/play-frame//r3l-pub"), "frame")
        self.assertEqual(player_surface_kind("/game-asset/r3l-pub//game.js"), "asset")

        client = self.app.test_client()
        for path in (
            "/play-frame//r3l-pub",
            "/play-frame///r3l-pub",
            "/game-asset/r3l-pub//game.js",
            "/game-asset//r3l-pub/game.js",
            "/play-frame//index.html",
        ):
            with self.subTest(path=path):
                response = client.get(path)
                self._assert_player_error(response)
                response.close()

        head = client.head("/play-frame//r3l-pub")
        self.addCleanup(head.close)
        self.assertNotIn(head.status_code, {301, 302, 303, 307, 308})
        self.assertFalse(head.headers.get("Location"))
        self.assertNotIn("Set-Cookie", head.headers)
        self.assertEqual(_parse_csp(head.headers.get("Content-Security-Policy", "")).get("child-src"), "'none'")

        frame = client.get("/play-frame/r3l-pub")
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        self.assertIn(b"R3L-LIVE", frame.data)
        self.assertNotIn("Set-Cookie", frame.headers)
        asset = client.get("/game-asset/r3l-pub/game.js")
        self.addCleanup(asset.close)
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"window.r3l=1", asset.data)

        from app.db import fetchone, get_db
        from app.services.auth_service import persist_login_session

        logged = self.app.test_client()
        with get_db() as db:
            user = fetchone(
                db, "SELECT id, auth_version FROM users WHERE username = ?", ("r3lplayer",)
            )
        with logged.session_transaction() as session:
            persist_login_session(session, user["id"], auth_version=user["auth_version"])
            session.permanent = True
        logged_slash = logged.get("/play-frame//r3l-pub")
        self.addCleanup(logged_slash.close)
        self._assert_player_error(logged_slash)
        crlf = client.get("/play-frame//r3l-pub%0d%0aSet-Cookie:%20pwn=1")
        self.addCleanup(crlf.close)
        self._assert_player_error(crlf)
        self.assertNotIn("pwn", (crlf.headers.get("Set-Cookie") or "").lower())


class CsrfBytesInvariantTests(unittest.TestCase):
    """Invariant 39 — CSRF compare is UTF-8 bytes, never Py3.9 str digest (Lane E 088)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app

        cls.app = create_app()
        cls.app.config.update(TESTING=True)

    @classmethod
    def tearDownClass(cls):
        cls.app = None
        cls._tmp.cleanup()
        for mod in list(sys.modules):
            if mod == "app" or mod.startswith("app."):
                del sys.modules[mod]

    def test_i39_csrf_compare_uses_utf8_bytes(self):
        from app.services.csrf import _tokens_match, csrf_protect, validate_csrf

        match_src = inspect.getsource(_tokens_match)
        self.assertTrue(
            '.encode("ascii")' in match_src or '.encode("utf-8")' in match_src,
            match_src,
        )
        self.assertIn("compare_digest", match_src)
        validate_src = inspect.getsource(validate_csrf)
        self.assertIn("_tokens_match", validate_src)
        protect_src = inspect.getsource(csrf_protect)
        self.assertIn('("POST", "PUT", "PATCH", "DELETE")', protect_src)

        self.assertTrue(_tokens_match("token-urlsafe", "token-urlsafe"))
        self.assertFalse(_tokens_match("token-urlsafe", "token-urlsafeX"))
        for provided in ("\ufefftoken-urlsafe", "token-urlsafeé", "token-urlsafe😀", "token-urlsafe\u00ff"):
            with self.subTest(provided=provided):
                try:
                    matched = _tokens_match("token-urlsafe", provided)
                except TypeError:
                    self.fail("CSRF compare raised TypeError on non-ASCII")
                self.assertFalse(matched)

        client = self.app.test_client()
        login_page = client.get("/login")
        login_page.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        secret = self.app.config["SECRET_KEY"]
        for label, value in (
            ("bom", "\ufeff" + token),
            ("accent", token + "é"),
            ("emoji", token + "😀"),
            ("latin1", token + "\u00ff"),
        ):
            with self.subTest(label=label):
                response = client.post(
                    "/login",
                    data={"login": "nobody", "password": "x", "csrf_token": value},
                )
                body = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 400, label)
                self.assertNotIn("TypeError", body)
                self.assertNotIn("compare_digest", body)
                self.assertNotIn(secret, body)
                self.assertNotIn("Traceback", body)
                response.close()

        ok = client.post(
            "/login",
            data={"login": "nobody", "password": "x", "csrf_token": token},
        )
        self.addCleanup(ok.close)
        self.assertNotEqual(ok.status_code, 400)
        self.assertNotEqual(ok.status_code, 500)


class DocCodeDriftTests(unittest.TestCase):
    """CBG-SEC-187: stated rules must name the round-2 controls, not lag the code."""

    def test_invariants_36_39_are_stated_and_name_the_controls(self):
        text = INVARIANTS_PATH.read_text(encoding="utf-8")
        self.assertRegex(text, r"36\.\s+.*public_id")
        self.assertRegex(text, r"36\.\s+.*lower", re.I)
        self.assertRegex(text, r"37\.\s+.*file_size")
        self.assertIn("file_size + 1", text)
        self.assertRegex(text, r"38\.\s+.*play-frame")
        self.assertTrue("merge_slashes" in text or "//" in text)
        self.assertRegex(text, r"39\.\s+.*CSRF")
        self.assertTrue("utf-8" in text.lower() or "UTF-8" in text)
        self.assertIn("test_security_gauntlet_r3l.py", text)

    def test_machine_check_pointer_includes_r3l(self):
        text = INVARIANTS_PATH.read_text(encoding="utf-8")
        self.assertIn("test_security_gauntlet_r3l.py", text)
        baseline = BASELINE_PATH.read_text(encoding="utf-8")
        self.assertIn("test_security_gauntlet_r3l", baseline)

    def test_handoff_csrf_mentions_utf8_byte_compare(self):
        handoff = HANDOFF_PATH.read_text(encoding="utf-8")
        self.assertIn("PUT", handoff)
        self.assertIn("PATCH", handoff)
        self.assertIn("DELETE", handoff)
        self.assertTrue(
            re.search(r"utf-8|UTF-8|bytes", handoff, re.I),
            "HANDOFF CSRF text must mention UTF-8/bytes compare (CBG-SEC-088)",
        )

    def test_handoff_and_hypotheses_do_not_claim_missing_round2_writeups(self):
        handoff = AGENT_HANDOFF_PATH.read_text(encoding="utf-8")
        self.assertNotIn(
            "Optional: copy CBG-SEC-018–022 / 028–037 / 043–047 / 053–057 from lane reports into `findings/`",
            handoff,
        )
        hypotheses = HYPOTHESES_PATH.read_text(encoding="utf-8")
        self.assertTrue(
            re.search(r"068.?127|078.?087|findings file completeness", hypotheses, re.I),
            "HYPOTHESES must record 068–127 findings completeness (CBG-SEC-183)",
        )

    def test_new_findings_do_not_reintroduce_prompt_r2_as_portal(self):
        for number in ROUND3_LANE_L_IDS:
            path = _finding_path(number)
            self.assertTrue(path.is_file(), path)
            text = path.read_text(encoding="utf-8")
            if re.search(r"\bR2\b", text):
                self.assertTrue(
                    re.search(r"no R2|not Portal|Engine|STORAGE_BACKEND=local", text, re.I),
                    f"CBG-SEC-{number:03d} mentions R2 without scoping it off Portal",
                )


class MutationReattackTests(unittest.TestCase):
    def test_public_id_unicode_and_hyphen_mutations_still_rejected(self):
        from app.storage_paths import StoragePathError, safe_public_id

        for public_id in (
            "İcafebabe00000001",
            "cafébabe00000001",
            "\u212acafebabe000001",
            "CAFE-BABE",
            " CafeBabe",
            "cafebabe00000001\n",
        ):
            with self.subTest(public_id=repr(public_id)):
                with self.assertRaises(StoragePathError):
                    safe_public_id(public_id)

    def test_one_byte_stored_tail_and_short_compress_size_still_rejected(self):
        one_byte = _closed(_stored_prefix_lie(tail=b"X"))
        self.assertFalse(one_byte["ok"], one_byte)
        from tests.test_security_gauntlet_r2a import _pack_members

        prefix = b"window.SAFE=1;"
        short = _pack_members(
            [
                ("index.html", HTML, 0, len(HTML), len(HTML), HTML),
                ("a.js", prefix, 0, len(prefix) - 1, len(prefix), prefix),
            ]
        )
        result = _closed(short)
        self.assertFalse(result["ok"], result)

    def test_csrf_nul_pad_and_query_only_still_400(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app
        from app.services.csrf import _tokens_match

        self.addCleanup(lambda: [sys.modules.pop(name) for name in list(sys.modules) if name == "app" or name.startswith("app.")])
        try:
            matched = _tokens_match("abc", "abc\x00")
        except TypeError:
            self.fail("NUL CSRF compare raised TypeError")
        self.assertFalse(matched)
        self.assertFalse(_tokens_match("abc", " abc "))

        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        page = client.get("/login")
        page.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        padded = client.post(
            "/login",
            data={"login": "nobody", "password": "x", "csrf_token": " " + token + " "},
        )
        self.assertEqual(padded.status_code, 400)
        padded.close()
        query_only = client.post(
            "/login",
            query_string={"csrf_token": token},
            data={"login": "nobody", "password": "x"},
        )
        self.assertEqual(query_only.status_code, 400)
        query_only.close()
        nul = client.post(
            "/login",
            data={"login": "nobody", "password": "x", "csrf_token": token + "\x00"},
        )
        self.assertEqual(nul.status_code, 400)
        nul.close()

    def test_deflate_lie_reader_does_not_return_claimed_prefix(self):
        from app.services.game_validate import _read_inspected_member

        payload = _deflate_prefix_lie()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            info = next(item for item in zf.infolist() if item.filename.endswith(".js"))
            try:
                data = _read_inspected_member(zf, info)
            except Exception:
                data = None
        self.assertTrue(data is None, "extra-byte read must not accept a DEFLATE size lie")

    def test_rtl_and_header_non_ascii_csrf_still_400(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app
        from app.services.csrf import _tokens_match

        self.addCleanup(
            lambda: [
                sys.modules.pop(name)
                for name in list(sys.modules)
                if name == "app" or name.startswith("app.")
            ]
        )
        try:
            matched = _tokens_match("token", "\u202etoken")
        except TypeError:
            self.fail("RTL CSRF compare raised TypeError")
        self.assertFalse(matched)

        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        page = client.get("/login")
        page.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        rtl = client.post(
            "/login",
            data={"login": "nobody", "password": "x", "csrf_token": "\u202e" + token},
        )
        self.assertEqual(rtl.status_code, 400)
        self.assertNotIn("TypeError", rtl.get_data(as_text=True))
        rtl.close()
        header = client.post(
            "/login",
            data={"login": "nobody", "password": "x"},
            headers={"X-CSRF-Token": token + "é"},
        )
        self.assertEqual(header.status_code, 400)
        header.close()
        put = client.open(
            "/login",
            method="PUT",
            data={"login": "nobody", "password": "x", "csrf_token": "\ufeff" + token},
        )
        self.assertEqual(put.status_code, 400)
        put.close()

    def test_encoded_extra_slash_player_path_is_still_fail_closed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app
        from app.routes.api_play import player_surface_kind

        self.addCleanup(lambda: [sys.modules.pop(name) for name in list(sys.modules) if name == "app" or name.startswith("app.")])
        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        self.assertEqual(player_surface_kind("/play-frame%2f%2fr3l-pub"), "frame")
        response = client.get("/play-frame%2f%2fr3l-pub")
        self.addCleanup(response.close)
        self.assertNotIn(response.status_code, {301, 302, 303, 307, 308})
        if response.status_code >= 400:
            self.assertEqual(response.get_data(), b"Player resource unavailable.")
            self.assertFalse(response.headers.get("Location"))
            self.assertNotIn("Set-Cookie", response.headers)


if __name__ == "__main__":
    unittest.main()
