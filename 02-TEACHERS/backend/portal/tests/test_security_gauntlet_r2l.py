"""Wave-2 Round-2 Lane L: doc/invariants machine checks (CBG-SEC-123–127).

Seeds (round-1 leftovers, not a re-report of 063–067):
1. Lane E server-side session `sid`, Lane F `game_dir`, Lane G DEBUG pin
2. SECURITY_INVARIANTS.md vs code after parallel round-1 edits
3. Missing findings/CBG-SEC-018–022, 028–037, 043–047, 053–057
4. Prompt/R2 mismatch regressions in docs

Markdown string presence is never the only proof that an invariant holds.
"""
from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
from tests.security_workspace import AUDIT_ROOT, WORKSPACE
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "r2l-invariants-secret-key-32chars!")

from tests.test_security_gauntlet_w2l_invariants import (  # noqa: E402
    INVARIANT_TO_TESTS as W2L_INVARIANT_TO_TESTS,
)


FINDINGS_DIR = AUDIT_ROOT / "findings"
INVARIANTS_PATH = AUDIT_ROOT / "SECURITY_INVARIANTS.md"
AUDIT_DOCS = (
    INVARIANTS_PATH,
    AUDIT_ROOT / "TEST_MATRIX.md",
    AUDIT_ROOT / "PROGRESS.md",
    AUDIT_ROOT / "SECURITY_AUDIT_REPORT.md",
    AUDIT_ROOT / "AGENT_HANDOFF.md",
    AUDIT_ROOT / "HYPOTHESES.md",
    ROOT / "docs" / "HANDOFF_V3.md",
    ROOT / "docs" / "SECURITY_BASELINE.md",
)

# Round-1 IDs that had tests + lane reports but no findings/*.md writeup.
MISSING_ROUND1_FINDING_IDS = tuple(
    list(range(18, 23))
    + list(range(24, 28))
    + list(range(28, 38))
    + list(range(43, 48))
    + list(range(53, 58))
)
ROUND2_FINDING_IDS = (123, 124, 125, 126, 127)

# Numbered invariants added in round 2 (Lane E/F/G controls that round-1 L omitted).
R2L_INVARIANT_TO_TESTS = {
    33: ("SessionSidInvariantTests.test_i33_authenticated_cookie_requires_live_server_sid",),
    34: ("GameDirInvariantTests.test_i34_game_dir_rejects_path_fragments_and_forbidden_kinds",),
    35: ("DebugPinInvariantTests.test_i35_create_app_pins_debug_false_despite_flask_debug",),
}

FORBIDDEN_DOC_PHRASES = (
    "storage/quarantine is created but unused",
    "Directory created unused; validation is in-request",
    "STAGING-ONLY: live PLAYER_BASE_URL, R2, Terminal launch.",
    "Point R2 lifecycle rules at `games/`.",
)

PORTAL_USES_R2_LIES = (
    "Portal v3.2 uses R2",
    "Portal uses R2 ingest",
    "Portal ingest is R2",
    "STORAGE_BACKEND=r2 is supported",
)


def _parse_numbered_invariants(text: str):
    numbers = []
    for line in text.splitlines():
        match = re.match(r"^(\d+)\.\s+\S", line)
        if match:
            numbers.append(int(match.group(1)))
    return numbers


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "r2l.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "r2l-invariants-secret-key-32chars!",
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
        "LEGACY_STORAGE_ROOTS": "",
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
            "SECRET_KEY": "production-r2l-secret-key-32chars!!",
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


def _finding_path(number: int) -> Path:
    return FINDINGS_DIR / f"CBG-SEC-{number:03d}.md"


def _collect_test_names(module):
    found = set()
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)

    def walk(item):
        if isinstance(item, unittest.TestSuite):
            for child in item:
                walk(child)
            return
        found.add(f"{item.__class__.__name__}.{item._testMethodName}")

    walk(suite)
    return found


class FindingsFileCoverageTests(unittest.TestCase):
    """CBG-SEC-123: every reserved round-1 ID has a findings writeup."""

    def test_missing_round1_finding_ids_have_files(self):
        missing = [n for n in MISSING_ROUND1_FINDING_IDS if not _finding_path(n).is_file()]
        self.assertEqual(missing, [], f"missing findings writeups: {missing}")

    def test_round2_lane_l_finding_ids_have_files(self):
        missing = [n for n in ROUND2_FINDING_IDS if not _finding_path(n).is_file()]
        self.assertEqual(missing, [], f"missing round-2 findings: {missing}")

    def test_each_required_finding_has_status_severity_and_id(self):
        for number in MISSING_ROUND1_FINDING_IDS + ROUND2_FINDING_IDS:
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
        closed = ("NOT USED", "ACCEPTED RESIDUAL", "CLOSED")
        for number in MISSING_ROUND1_FINDING_IDS + ROUND2_FINDING_IDS:
            path = _finding_path(number)
            text = path.read_text(encoding="utf-8")
            status_match = re.search(r"-\s+\*\*Status:\*\*\s+(.+)", text)
            self.assertIsNotNone(status_match, path)
            status = status_match.group(1)
            if any(token in status for token in closed):
                continue
            self.assertTrue(
                "Regression" in text or "regression" in text,
                f"{path} FIXED writeup must name a regression test",
            )


class NumberedInvariantCoverageTests(unittest.TestCase):
    def test_every_stated_invariant_has_a_real_function_check(self):
        numbers = _parse_numbered_invariants(INVARIANTS_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(max(numbers), 35)
        self.assertEqual(numbers, list(range(1, max(numbers) + 1)), numbers)
        mapping = dict(W2L_INVARIANT_TO_TESTS)
        mapping.update(R2L_INVARIANT_TO_TESTS)
        from tests.test_security_gauntlet_r3l import R3L_INVARIANT_TO_TESTS

        mapping.update(R3L_INVARIANT_TO_TESTS)
        self.assertEqual(set(mapping), set(numbers), "mapped tests != numbered invariants")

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


class SessionSidInvariantTests(unittest.TestCase):
    """Invariant 33 — live server-side sid (Lane E)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _fresh_env(cls._tmp.name)
        from app import create_app
        from app import config as app_config

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.cookie_name = app_config.SESSION_COOKIE_NAME

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        cls.app = None
        for mod in list(sys.modules):
            if mod == "app" or mod.startswith("app."):
                del sys.modules[mod]

    def setUp(self):
        self.client = self.app.test_client()

    def _csrf(self, client=None):
        client = client or self.client
        response = client.get("/")
        response.close()
        with client.session_transaction() as session:
            return session["_csrf"]

    def _create_user(self, username):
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
                    "teacher",
                    now,
                    now,
                    now,
                ),
            )
            return fetchone(db, "SELECT * FROM users WHERE username = ?", (username,))

    def _login(self, username, client=None):
        client = client or self.app.test_client()
        response = client.post(
            "/login",
            data={
                "login": username,
                "password": "SecurePass!23",
                "csrf_token": self._csrf(client),
            },
        )
        response.close()
        return client

    def test_i33_authenticated_cookie_requires_live_server_sid(self):
        from app.factory import create_app
        from app.db import execute, fetchone, get_db
        from app.services.security import iso, utcnow

        source = inspect.getsource(create_app)
        self.assertIn('session.get("sid")', source)
        self.assertIn("SELECT user_id, expires_at FROM sessions WHERE id = ?", source)
        self.assertIn('isinstance(sid, str)', source)

        self._create_user("sidowner")
        self._create_user("sidother")
        owner = self._login("sidowner")
        other = self._login("sidother")
        dash = owner.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        dash.close()
        with owner.session_transaction() as session:
            sid = session["sid"]
            uid = session["uid"]
            self.assertIsInstance(sid, str)
            self.assertTrue(sid)
            self.assertIsInstance(uid, int)
        with other.session_transaction() as session:
            other_sid = session["sid"]
        with get_db() as db:
            row = fetchone(db, "SELECT user_id FROM sessions WHERE id = ?", (sid,))
        self.assertIsNotNone(row)
        self.assertEqual(int(row["user_id"]), uid)

        nosid = self.app.test_client()
        with nosid.session_transaction() as session:
            session["uid"] = uid
            session["auth_v"] = 1
        missing = nosid.get("/dashboard")
        self.assertEqual(missing.status_code, 302)
        self.assertIn("/login", missing.headers.get("Location", ""))
        missing.close()

        logout = owner.post("/logout", data={"csrf_token": self._csrf(owner)})
        self.assertEqual(logout.status_code, 302)
        logout.close()
        with get_db() as db:
            gone = fetchone(db, "SELECT id FROM sessions WHERE id = ?", (sid,))
        self.assertIsNone(gone)
        replay = self.app.test_client()
        with replay.session_transaction() as session:
            session["uid"] = uid
            session["auth_v"] = 1
            session["sid"] = sid
        stolen = replay.get("/dashboard")
        self.assertEqual(stolen.status_code, 302)
        stolen.close()

        swapped = self.app.test_client()
        with swapped.session_transaction() as session:
            session["uid"] = uid
            session["auth_v"] = 1
            session["sid"] = other_sid
        cross = swapped.get("/dashboard")
        self.assertEqual(cross.status_code, 302)
        cross.close()

        live = self._login("sidowner", client=self.app.test_client())
        with live.session_transaction() as session:
            live_sid = session["sid"]
        with get_db() as db:
            execute(
                db,
                "UPDATE sessions SET expires_at = ? WHERE id = ?",
                (iso(utcnow() - timedelta(seconds=1)), live_sid),
            )
        expired = live.get("/dashboard")
        self.assertEqual(expired.status_code, 302)
        expired.close()

    def test_sid_type_and_truncation_mutations_cannot_authenticate(self):
        user = self._create_user("sidmut")
        browser = self._login("sidmut", client=self.app.test_client())
        with browser.session_transaction() as session:
            sid = session["sid"]
            uid = session["uid"]
        self.assertEqual(int(user["id"]), uid)
        mutations = (
            ("empty", ""),
            ("whitespace", " "),
            ("truncated", sid[:8]),
            ("integer", 1),
            ("none_as_missing", None),
        )
        for label, value in mutations:
            with self.subTest(label=label):
                forged = self.app.test_client()
                with forged.session_transaction() as session:
                    session["uid"] = uid
                    session["auth_v"] = 1
                    if value is not None:
                        session["sid"] = value
                response = forged.get("/dashboard")
                self.assertEqual(response.status_code, 302, label)
                self.assertIn("/login", response.headers.get("Location", ""))
                response.close()


class GameDirInvariantTests(unittest.TestCase):
    """Invariant 34 — public_id / kind jail (Lane F)."""

    def test_i34_game_dir_rejects_path_fragments_and_forbidden_kinds(self):
        from app.storage_paths import (
            StoragePathError,
            game_dir,
            game_version_root,
            kind_dir,
            safe_public_id,
        )

        self.assertIn("safe_public_id", inspect.getsource(kind_dir))
        self.assertIn("_ALLOWED_KINDS", inspect.getsource(kind_dir))
        self.assertIn("kind_dir(\"games\"", inspect.getsource(game_dir))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "games").mkdir()
            allowed = game_dir("real-colour-rush", root=root)
            self.assertEqual(allowed, (root / "games" / "real-colour-rush").resolve())
            hyphen = game_dir("game_alice_0001", root=root)
            self.assertTrue(str(hyphen).startswith(str((root / "games").resolve())))

            for public_id in (
                "../escape_pub",
                "../../escape_pub",
                "foo/../bar",
                "foo/bar",
                "..",
                ".",
                "",
                "has\\slash",
                "bad\x00id",
                "abc/def",
            ):
                with self.subTest(public_id=public_id):
                    with self.assertRaises(StoragePathError):
                        game_dir(public_id, root=root)

            for kind in ("quarantine", "r2", "R2", "..", "games/../quarantine", ""):
                with self.subTest(kind=kind):
                    with self.assertRaises(StoragePathError):
                        kind_dir(kind, "aabbccddeeff0011", root=root)

            for version in (0, -1):
                with self.subTest(version=version):
                    with self.assertRaises(StoragePathError):
                        game_version_root("aabbccddeeff0011", version, root=root)

    def test_kind_dir_allowlist_excludes_quarantine_and_r2(self):
        import app.storage_paths as storage_paths

        allowed = storage_paths._ALLOWED_KINDS
        self.assertEqual(allowed, frozenset({"games", "sources", "uploads", "logs", "backups"}))
        self.assertNotIn("quarantine", allowed)
        self.assertNotIn("r2", allowed)
        from app import config
        from unittest.mock import patch
        with tempfile.TemporaryDirectory(prefix="cbg-storage-invariant-") as tmp:
            root = Path(tmp)
            with patch.object(config, "STORAGE", root):
                config.initialize_storage()
            self.assertEqual({p.name for p in root.iterdir()}, set(allowed))


class DebugPinInvariantTests(unittest.TestCase):
    """Invariant 35 — WSGI DEBUG pin (Lane G)."""

    def test_i35_create_app_pins_debug_false_despite_flask_debug(self):
        factory_src = (ROOT / "app" / "factory.py").read_text(encoding="utf-8")
        self.assertIn('app.config["DEBUG"] = False', factory_src)
        wsgi_src = (ROOT / "wsgi.py").read_text(encoding="utf-8")
        self.assertIn("app.debug = False", wsgi_src)
        self.assertIn('app.config["DEBUG"] = False', wsgi_src)
        run_src = (ROOT / "run.py").read_text(encoding="utf-8")
        self.assertNotIn("debug=True", run_src)
        self.assertIn("debug=bool(config.IS_DEV)", run_src)

        code = (
            "import json; from app.factory import create_app; app=create_app(); "
            "print(json.dumps({'debug': bool(app.debug), "
            "'config_debug': bool(app.config.get('DEBUG'))}))"
        )
        completed = _config_subprocess(code, FLASK_DEBUG="1")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["debug"])
        self.assertFalse(payload["config_debug"])

    def test_flask_debug_spelling_mutations_still_pin_false(self):
        code = (
            "import json; from app.factory import create_app; app=create_app(); "
            "print(json.dumps({'debug': bool(app.debug), "
            "'config_debug': bool(app.config.get('DEBUG'))}))"
        )
        for value in ("1", "true", "TRUE", "yes", "on", "True"):
            with self.subTest(FLASK_DEBUG=value):
                completed = _config_subprocess(code, FLASK_DEBUG=value, DEBUG="1")
                self.assertEqual(completed.returncode, 0, completed.stderr)
                payload = json.loads(completed.stdout)
                self.assertFalse(payload["debug"])
                self.assertFalse(payload["config_debug"])


class DocCodeDriftTests(unittest.TestCase):
    """CBG-SEC-127: stated rules must match factory/storage, not prompt leftovers."""

    def test_csrf_invariant_matches_factory_mutating_methods(self):
        from app.factory import create_app
        from app.services.csrf import csrf_protect

        factory_src = inspect.getsource(create_app)
        csrf_src = inspect.getsource(csrf_protect)
        self.assertIn('("POST", "PUT", "PATCH", "DELETE")', factory_src)
        self.assertIn('("POST", "PUT", "PATCH", "DELETE")', csrf_src)
        invariants = INVARIANTS_PATH.read_text(encoding="utf-8")
        item5 = None
        for line in invariants.splitlines():
            if line.startswith("5."):
                item5 = line
                break
        self.assertIsNotNone(item5)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertIn(method, item5)
        self.assertIn("player", item5.lower())
        handoff = (ROOT / "docs" / "HANDOFF_V3.md").read_text(encoding="utf-8")
        self.assertIn("PUT", handoff)
        self.assertIn("PATCH", handoff)
        self.assertIn("DELETE", handoff)
        self.assertIn("play-frame", handoff)

    def test_csrf_put_patch_delete_without_token_are_400_not_skipped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app

        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        for method in ("PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                response = client.open("/login", method=method, data={"login": "x"})
                self.assertEqual(response.status_code, 400, method)
                response.close()

    def test_stale_quarantine_and_prompt_r2_phrases_are_gone(self):
        # Current architecture docs must not keep the pre-fix wording. Historical
        # findings (065/066) may quote that wording as the bug they closed.
        for path in AUDIT_DOCS:
            self.assertTrue(path.is_file(), path)
            text = path.read_text(encoding="utf-8")
            for phrase in FORBIDDEN_DOC_PHRASES:
                with self.subTest(path=str(path), phrase=phrase):
                    self.assertNotIn(phrase, text)
            for phrase in PORTAL_USES_R2_LIES:
                with self.subTest(path=str(path), lie=phrase):
                    self.assertNotIn(phrase, text)
        for path in FINDINGS_DIR.glob("CBG-SEC-*.md"):
            text = path.read_text(encoding="utf-8")
            for phrase in PORTAL_USES_R2_LIES:
                with self.subTest(path=str(path), lie=phrase):
                    self.assertNotIn(phrase, text)

    def test_invariants_33_35_are_stated_and_name_the_controls(self):
        text = INVARIANTS_PATH.read_text(encoding="utf-8")
        self.assertIn("sessions.id", text)
        self.assertRegex(text, r"33\.\s+.*\bsid\b")
        self.assertRegex(text, r"34\.\s+.*game_dir")
        self.assertRegex(text, r"35\.\s+.*DEBUG")
        self.assertIn("FLASK_DEBUG", text)
        self.assertIn("kind_dir", text)
        self.assertIn("test_security_gauntlet_r2l.py", text)

    def test_new_findings_do_not_reintroduce_prompt_r2_as_portal(self):
        for number in ROUND2_FINDING_IDS:
            text = _finding_path(number).read_text(encoding="utf-8")
            if re.search(r"\bR2\b", text):
                self.assertTrue(
                    re.search(r"no R2|not Portal|Engine|STORAGE_BACKEND=local", text, re.I),
                    f"CBG-SEC-{number:03d} mentions R2 without scoping it off Portal",
                )


class MutationReattackTests(unittest.TestCase):
    def test_invariant_32_r2_case_mutations_still_fail_closed(self):
        for backend in ("r2", "R2", " s3", "queue", "local,r2"):
            with self.subTest(backend=backend):
                completed = _config_subprocess("from app import config", STORAGE_BACKEND=backend)
                self.assertEqual(completed.returncode, 2, completed.stderr)

    def test_kind_case_and_leading_hyphen_public_id_still_rejected(self):
        from app.storage_paths import StoragePathError, kind_dir, safe_public_id

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "games").mkdir()
            for kind in ("GAMES", "Games", "SOURCES"):
                with self.subTest(kind=kind):
                    with self.assertRaises(StoragePathError):
                        kind_dir(kind, "aabbccddeeff0011", root=root)
            for public_id in ("-leading", "_underscore_first", " space", "ok id"):
                with self.subTest(public_id=public_id):
                    with self.assertRaises(StoragePathError):
                        safe_public_id(public_id)

    def test_put_with_header_csrf_is_rejected_after_the_guard_not_skipped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app

        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        token_resp = client.get("/login")
        token_resp.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        response = client.open(
            "/login",
            method="PUT",
            data={"login": "nobody", "password": "x"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 405)
        self.assertNotEqual(response.status_code, 200)
        response.close()

    def test_query_only_csrf_is_still_400(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        _fresh_env(tmp.name)
        from app import create_app

        app = create_app()
        app.config.update(TESTING=True)
        client = app.test_client()
        token_resp = client.get("/login")
        token_resp.close()
        with client.session_transaction() as session:
            token = session["_csrf"]
        response = client.post(
            "/login",
            query_string={"csrf_token": token},
            data={"login": "nobody", "password": "x"},
        )
        self.assertEqual(response.status_code, 400)
        response.close()


if __name__ == "__main__":
    unittest.main()
