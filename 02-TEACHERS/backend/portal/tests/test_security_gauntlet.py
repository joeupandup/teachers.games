"""Permanent adversarial gauntlet for Creator Portal upload, player, and authz.

These tests are the regression spine for security-audit/. They must fail closed
on confirmed attack classes and still accept a realistic browser-ready game.
"""
from __future__ import annotations

import hashlib
import html as html_module
import io
import json
import os
import random
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
from tests.security_workspace import WORKSPACE
sys.path.insert(0, str(ROOT))

os.environ.setdefault("CBG_DEV", "1")
os.environ.setdefault("CBG_SKIP_DOTENV", "1")
os.environ.setdefault("SECRET_KEY", "security-gauntlet-secret-key-32chars!!")

from app.services.game_validate import (  # noqa: E402
    MAX_ARCHIVE_PATH_DEPTH,
    extract_zip_to,
    validate_html_document,
    validate_zip_bytes,
)


def _fresh_env(tmpdir, **extra):
    env = {
        "STORAGE_ROOT": tmpdir,
        "DATABASE_PATH": str(Path(tmpdir) / "gauntlet.sqlite3"),
        "DATABASE_URL": "",
        "SECRET_KEY": "security-gauntlet-secret-key-32chars!!",
        "BASE_PATH": "",
        "PUBLIC_BASE_URL": "https://classboardgames.com/upload",
        "PLAYER_BASE_URL": "",
        "MAIL_ENABLED": "1",
        "SMTP_HOST": "smtp.test.local",
        "SMTP_PORT": "587",
        "SMTP_USERNAME": "user",
        "SMTP_PASSWORD": "pass",
        "SMTP_FROM": "noreply@test.local",
        "SMTP_REQUIRE_STARTTLS": "1",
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
    }
    env.update(extra)
    os.environ.update(env)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]


def _first_csp_directive(csp, name):
    """Return the first CSP directive value for `name` (CSP3 first-wins)."""
    prefix = name.lower() + " "
    for part in csp.split(";"):
        item = " ".join(part.strip().split())
        lowered = item.lower()
        if lowered == name.lower():
            return ""
        if lowered.startswith(prefix):
            return item.split(" ", 1)[1]
    return ""


def _zip_bytes(files, compression=zipfile.ZIP_DEFLATED):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression) as archive:
        for name, content in files:
            archive.writestr(name, content)
    return payload.getvalue()


LEGITIMATE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Classroom Quiz</title>
  <link rel="stylesheet" href="styles.css">
  <script type="module" src="game.mjs"></script>
</head>
<body>
  <h1>Classroom Quiz</h1>
  <canvas id="board" width="320" height="180"></canvas>
  <img src="assets/star.png" alt="star">
  <audio src="assets/ding.wav"></audio>
  <button id="play">Play</button>
</body>
</html>
"""
LEGITIMATE_CSS = "body{font-family:system-ui}button{padding:8px}"
LEGITIMATE_MODULE = "import {boot} from './engine.js'; boot();"
LEGITIMATE_ENGINE = "export function boot(){ window.gameReady = true; }"
# 1x1 PNG
LEGITIMATE_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
LEGITIMATE_WAV = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00"


def legitimate_package():
    return _zip_bytes([
        ("index.html", LEGITIMATE_HTML),
        ("styles.css", LEGITIMATE_CSS),
        ("game.mjs", LEGITIMATE_MODULE),
        ("engine.js", LEGITIMATE_ENGINE),
        ("assets/star.png", LEGITIMATE_PNG),
        ("assets/ding.wav", LEGITIMATE_WAV),
    ])


class IngestGauntletTests(unittest.TestCase):
    def test_legitimate_browser_game_is_accepted(self):
        result = validate_zip_bytes(legitimate_package())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["playable_entry"], "index.html")
        self.assertGreaterEqual(result["file_count"], 6)

    def test_encoded_javascript_and_data_html_protocols_are_rejected(self):
        samples = {
            "plain": '<!doctype html><a href="javascript:alert(1)">x</a>',
            "entity_colon": '<!doctype html><a href="javascript&#58;alert(1)">x</a>',
            "hex_colon": '<!doctype html><a href="javascript&#x3a;alert(1)">x</a>',
            "named_colon": '<!doctype html><a href="javascript&colon;alert(1)">x</a>',
            "full_entity": (
                '<!doctype html><a href="'
                "&#106;&#97;&#118;&#97;&#115;&#99;&#114;&#105;&#112;&#116;&#58;alert(1)"
                '">x</a>'
            ),
            "double_entity": '<!doctype html><a href="javascript&amp;#58;alert(1)">x</a>',
            "vbscript": '<!doctype html><a href="vbscript:msgbox(1)">x</a>',
            "data_html": '<!doctype html><a href="data:text/html,<script>alert(1)</script>">x</a>',
        }
        for label, html in samples.items():
            with self.subTest(label=label):
                result = validate_html_document(html)
                self.assertFalse(result["ok"], result)
                self.assertTrue(
                    any(
                        "javascript:" in item or "data:text/html" in item
                        for item in result["errors"]
                    ),
                    result["errors"],
                )

    def test_svg_iframe_and_script_in_zip_are_rejected(self):
        payload = _zip_bytes([
            ("index.html", "<!doctype html><html><img src='icon.svg'></html>"),
            (
                "icon.svg",
                "<svg xmlns='http://www.w3.org/2000/svg'>"
                "<iframe src='https://evil.example'></iframe>"
                "<script>alert(1)</script></svg>",
            ),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("iframe" in item.lower() for item in result["errors"]))

    def test_css_javascript_url_is_rejected(self):
        payload = _zip_bytes([
            ("index.html", "<!doctype html><html><link rel='stylesheet' href='x.css'></html>"),
            ("x.css", "body{background:url(javascript:alert(1))}"),
        ])
        result = validate_zip_bytes(payload)
        self.assertFalse(result["ok"], result)
        self.assertTrue(any("javascript:" in item for item in result["errors"]), result["errors"])

    def test_path_traversal_spellings_are_rejected(self):
        names = (
            "../escape.html",
            "../../etc/passwd",
            "nested/../../../escape.js",
            "/absolute.js",
            "assets\\..\\escape.js",
            "..\\escape.js",
            "foo/./bar.js",
            "foo//bar.js",
            "foo/../bar.js",
            "C:/Windows/system.ini",
            "foo/../../../../tmp/x.js",
        )
        for name in names:
            with self.subTest(name=name):
                result = validate_zip_bytes(_zip_bytes([
                    ("index.html", "<!doctype html><html></html>"),
                    (name, "x"),
                ], zipfile.ZIP_STORED))
                self.assertFalse(result["ok"], result)

    def test_unicode_path_extra_field_cannot_escape_namespace(self):
        local_name = "ok.js"
        utf8_name = "../escape.js"
        payload = b"window.x=1"
        crc_name = zlib.crc32(local_name.encode("utf-8")) & 0xFFFFFFFF
        extra = (
            struct.pack("<HH", 0x7075, 5 + len(utf8_name.encode("utf-8")))
            + b"\x01"
            + struct.pack("<I", crc_name)
            + utf8_name.encode("utf-8")
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("index.html", "<!doctype html><html></html>")
            info = zipfile.ZipInfo(local_name)
            info.extra = extra
            archive.writestr(info, payload)
        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
            names = [info.filename for info in archive.infolist()]
        result = validate_zip_bytes(buffer.getvalue())
        # Recent Python zipfile releases honor Info-ZIP Unicode Path metadata;
        # older runtimes use the central-directory spelling. Test the actual
        # name that this runtime will extract, not an obsolete parser assumption.
        if utf8_name in names:
            self.assertFalse(result["ok"], result)
        else:
            self.assertEqual(set(names), {"index.html", "ok.js"})
            self.assertTrue(result["ok"], result)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            if result["ok"]:
                extract_zip_to(buffer.getvalue(), dest)
                self.assertEqual((dest / "ok.js").read_bytes(), payload)
                self.assertEqual({p.name for p in dest.iterdir()}, {"index.html", "ok.js"})
            else:
                with self.assertRaises(ValueError):
                    extract_zip_to(buffer.getvalue(), dest)
                self.assertFalse(dest.exists())
            escaped = (Path(tmp) / "escape.js").resolve()
            self.assertFalse(escaped.is_file())
            resolved = dest.resolve()
            if dest.exists():
                for found in dest.rglob("*"):
                    if found.is_file():
                        found.resolve().relative_to(resolved)

    def test_deep_paths_are_rejected(self):
        # Pin the published invariant (24), not whatever the imported constant is.
        self.assertEqual(MAX_ARCHIVE_PATH_DEPTH, 24)
        at_limit = "/".join(["n"] * 23) + "/x.js"
        too_deep = "/".join(["n"] * 24) + "/x.js"
        accepted = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (at_limit, "x"),
        ]))
        self.assertTrue(accepted["ok"], accepted)
        rejected = validate_zip_bytes(_zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            (too_deep, "x"),
        ]))
        self.assertFalse(rejected["ok"], rejected)

    def test_filename_corpus_is_deterministic(self):
        names = [
            "assets/ok file.js",
            "assets/遊戲.js",
            "assets/🎮.js",
            "assets/café.js",
            "assets/a.b.c.js",
            "assets/.hidden.js",
        ]
        for name in names:
            with self.subTest(name=name):
                result = validate_zip_bytes(_zip_bytes([
                    ("index.html", "<!doctype html><html></html>"),
                    (name, "window.ok=true"),
                ]))
                self.assertTrue(result["ok"], result)

        rejected = [
            "assets/trailing.js.",
            "assets/trailing.js ",
            "assets/CON.js",
            "assets/\x01bell.js",
        ]
        for name in rejected:
            with self.subTest(rejected=name):
                result = validate_zip_bytes(_zip_bytes([
                    ("index.html", "<!doctype html><html></html>"),
                    (name, "x"),
                ], zipfile.ZIP_STORED))
                self.assertFalse(result["ok"])

    def test_malformed_and_empty_archives_fail_closed(self):
        empty = io.BytesIO()
        with zipfile.ZipFile(empty, "w"):
            pass
        self.assertFalse(validate_zip_bytes(empty.getvalue())["ok"])
        self.assertFalse(validate_zip_bytes(b"not a zip")["ok"])
        self.assertFalse(validate_zip_bytes(b"PK\x03\x04truncated")["ok"])

    def test_duplicate_and_casefold_entries_fail_closed(self):
        dup = _zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("assets/App.js", "a"),
            ("assets/app.js", "b"),
        ])
        self.assertFalse(validate_zip_bytes(dup)["ok"])

    def test_bounded_filename_fuzz_never_escapes_on_extract(self):
        rng = random.Random(20260909)
        alphabet = list("abc./\\:_- \x00..\n遊戲🎮")
        with tempfile.TemporaryDirectory() as tmp:
            dest_root = Path(tmp)
            extracted = 0
            forced = ("ok.js", "assets/star.js", "n/n/x.js")
            for name in forced:
                payload = _zip_bytes([
                    ("index.html", "<!doctype html><html></html>"),
                    (name, "window.ok=true"),
                ])
                result = validate_zip_bytes(payload)
                self.assertTrue(result["ok"], result)
                dest = dest_root / f"forced-{extracted}"
                extract_zip_to(payload, dest)
                extracted += 1
                resolved = dest.resolve()
                for found in dest.rglob("*"):
                    if found.is_file():
                        found.resolve().relative_to(resolved)
            for i in range(40):
                name = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 24)))
                if not name.strip("/.\\") or name[-1] == "/":
                    continue
                try:
                    payload = _zip_bytes([
                        ("index.html", "<!doctype html><html></html>"),
                        (name, "x"),
                    ], zipfile.ZIP_STORED)
                except (IndexError, ValueError, OSError, UnicodeError):
                    continue
                result = validate_zip_bytes(payload)
                if not result["ok"]:
                    continue
                dest = dest_root / f"case-{i}"
                extract_zip_to(payload, dest)
                extracted += 1
                resolved = dest.resolve()
                for found in dest.rglob("*"):
                    if found.is_file():
                        found.resolve().relative_to(resolved)
            self.assertGreaterEqual(extracted, 3)

    def test_extract_rejects_unvalidated_archive(self):
        payload = _zip_bytes([
            ("index.html", "<!doctype html><html></html>"),
            ("../escape.js", "x"),
        ], zipfile.ZIP_STORED)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                extract_zip_to(payload, Path(tmp) / "out")


class AuthzGauntletTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        _fresh_env(self._tmp.name)
        from app import create_app

        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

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
        response = self._post("/login", {"login": username, "password": "SecurePass!23"}, client=client)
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

    def _last_game_id(self, username):
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", (username,))
            game = fetchone(
                db,
                "SELECT id, slug, status, public_id FROM games WHERE owner_id = ? ORDER BY id DESC LIMIT 1",
                (owner["id"],),
            )
            return game

    def test_unauthenticated_upload_is_redirected(self):
        response = self._post(
            "/dashboard/games/new",
            {
                "title": "Nope",
                "ingest_path": "paste",
                "html": "<!DOCTYPE html><html></html>",
                "licence_id": str(self._licence_id()),
                "action": "publish",
                "ownership_attested": "1",
            },
            content_type="multipart/form-data",
        )
        self.assertIn(response.status_code, (302, 303, 401, 403))
        self.assertIn("/login", response.headers.get("Location", ""))

    def test_csrf_is_required_for_publish(self):
        self._create_user("csrfuser")
        client = self._login("csrfuser")
        response = client.post(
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
        self.assertEqual(response.status_code, 400)

    def test_creator_cannot_mutate_another_creators_game(self):
        self._create_user("alice")
        self._create_user("bob")
        alice = self._login("alice", client=self.app.test_client())
        created = self._create_game(alice, "Alice Game", action="draft")
        self.assertEqual(created.status_code, 302)
        game = self._last_game_id("alice")
        bob = self._login("bob", client=self.app.test_client())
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

    def test_forged_owner_fields_cannot_reassign_a_game(self):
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
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        game = self._last_game_id("ownerone")
        from app.db import fetchone, get_db

        with get_db() as db:
            owner = fetchone(db, "SELECT id FROM users WHERE username = ?", ("ownerone",))
            row = fetchone(db, "SELECT owner_id, public_id FROM games WHERE id = ?", (game["id"],))
        self.assertEqual(row["owner_id"], owner["id"])
        self.assertNotIn("..", row["public_id"])
        self.assertNotEqual(row["public_id"], "../other")

    def test_unpublished_and_draft_are_not_publicly_playable(self):
        self._create_user("publisher")
        client = self._login("publisher")
        self._create_game(client, "Soon Public", action="publish", attested=True)
        game = self._last_game_id("publisher")
        unpublish = self._post(
            f"/dashboard/games/{game['id']}/edit",
            {
                "action": "unpublish",
                "title": "Soon Public",
                "licence_id": str(self._licence_id()),
            },
            client=client,
        )
        self.assertEqual(unpublish.status_code, 302)
        anon = self.app.test_client()
        frame = anon.get(f"/play-frame/{game['slug']}")
        self.assertEqual(frame.status_code, 404)
        self.assertEqual(frame.get_data(as_text=True), "Player resource unavailable.")
        self.assertNotIn("Set-Cookie", frame.headers)

    def test_encoded_javascript_upload_is_rejected_at_publish(self):
        self._create_user("scripter")
        client = self._login("scripter")
        response = self._create_game(
            client,
            "Encoded JS",
            action="publish",
            attested=True,
            html=(
                '<!DOCTYPE html><html><a href="'
                "&#106;&#97;&#118;&#97;&#115;&#99;&#114;&#105;&#112;&#116;&#58;alert(1)"
                '">x</a></html>'
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"javascript:", response.data)
        self.assertNotEqual(response.status_code, 302)

    def test_api_fuzz_does_not_crash(self):
        self._create_user("fuzzer")
        client = self._login("fuzzer")
        payloads = [
            {"title": "x" * 5000, "ingest_path": "paste", "html": "<!DOCTYPE html><html></html>", "licence_id": "nope"},
            {"title": "Ok Game", "ingest_path": "not-a-mode", "html": "<!DOCTYPE html><html></html>", "licence_id": str(self._licence_id())},
            {"title": "Ok Game", "ingest_path": "paste", "html": None, "licence_id": str(self._licence_id())},
            {"title": "Ok Game", "ingest_path": "paste", "html": "\x00<html>", "licence_id": str(self._licence_id())},
            {"title": "游戏", "ingest_path": "paste", "html": "<!DOCTYPE html><html></html>", "licence_id": "-1"},
            {"title": "Ok Game", "ingest_path": "paste", "html": "<!DOCTYPE html><html></html>", "licence_id": "1" * 40},
        ]
        for payload in payloads:
            body = {k: v for k, v in payload.items() if v is not None}
            body["action"] = "draft"
            response = self._post("/dashboard/games/new", body, client=client, content_type="multipart/form-data")
            self.assertIn(response.status_code, (200, 400, 413, 422))
            self.assertNotIn(b"Traceback", response.data)

    def test_player_frame_has_child_src_none_and_no_same_origin(self):
        self._create_user("playeruser")
        client = self._login("playeruser")
        self._create_game(client, "Playable", action="publish", attested=True)
        game = self._last_game_id("playeruser")
        frame = self.app.test_client().get(f"/play-frame/{game['slug']}")
        self.addCleanup(frame.close)
        self.assertEqual(frame.status_code, 200)
        csp = frame.headers.get("Content-Security-Policy", "")
        self.assertEqual(_first_csp_directive(csp, "child-src"), "'none'")
        self.assertNotIn("allow-same-origin", csp)
        self.assertEqual(_first_csp_directive(csp, "connect-src"), "blob:")
        self.assertNotIn("Set-Cookie", frame.headers)


class PlayerWorkerContractTests(unittest.TestCase):
    def test_deployable_player_worker_matches_reviewed_fixture(self):
        fixture = ROOT / "tests/fixtures/cloudflare-player/player-worker.js"
        deployable = ROOT.parent / "cloudflare/player-worker.js"
        self.assertTrue(fixture.is_file())
        self.assertTrue(deployable.is_file())
        self.assertNotEqual(fixture.resolve(), deployable.resolve())
        REVIEWED_PLAYER_WORKER_SHA256 = (
            "f428fe7a022327ebfb1b7fc1df14cb87fdb7f2d1ba2c0b26866f30d5e2853d02"
        )
        fixture_digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
        deployable_digest = hashlib.sha256(deployable.read_bytes()).hexdigest()
        self.assertEqual(fixture_digest, REVIEWED_PLAYER_WORKER_SHA256)
        self.assertEqual(deployable_digest, REVIEWED_PLAYER_WORKER_SHA256)
        self.assertEqual(
            fixture_digest,
            deployable_digest,
            "Deployable player-worker.js drifted from the reviewed fixture.",
        )
        text = deployable.read_text(encoding="utf-8")
        self.assertNotIn("/_preview/", text)
        self.assertIn("_preview_session", text)
        self.assertIn("access-control-allow-origin", text)
        self.assertIn("isAsset", text)
        self.assertIn("child-src 'none'", text)
        self.assertNotIn("child-src *", text)
        self.assertIn("/^_preview_session(?:\\/|$)/i", text)

    def test_production_secure_cookie_uses_host_prefix(self):
        import subprocess

        env = {
            name: os.environ[name]
            for name in ("HOME", "LANG", "LC_ALL", "PATH", "TMPDIR")
            if name in os.environ
        }
        with tempfile.TemporaryDirectory() as tmp:
            env.update({
                "PYTHONPATH": str(ROOT),
                "CBG_SKIP_DOTENV": "1",
                "CBG_DEV": "0",
                "CBG_ENVIRONMENT": "production",
                "SECRET_KEY": "production-gauntlet-secret-key-32c",
                "PUBLIC_BASE_URL": "https://portal.classboardgames.com",
                "PORTAL_ORIGIN": "https://portal.classboardgames.com",
                "SESSION_COOKIE_SECURE": "1",
                "BASE_PATH": "",
                "STORAGE_ROOT": tmp,
                "DATABASE_PATH": str(Path(tmp) / "portal.sqlite3"),
                "DATABASE_URL": "",
                "MAX_GAME_PACKAGE_BYTES": "52428800",
            })
            completed = subprocess.run(
                [
                    sys.executable, "-B", "-c",
                    "from app import create_app, config; "
                    "app=create_app(); "
                    "r=app.test_client().get('/login', base_url=config.PUBLIC_BASE_URL); "
                    "print(config.SESSION_COOKIE_NAME); "
                    "print(r.headers.get('Set-Cookie',''))",
                ],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        self.assertGreaterEqual(len(lines), 2, completed.stdout)
        self.assertEqual(lines[0], "__Host-cbg_portal_session")
        cookie = lines[1]
        self.assertTrue(cookie.startswith("__Host-cbg_portal_session="), cookie)
        for attribute in ("Secure", "HttpOnly", "Path=/"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain=", cookie)


if __name__ == "__main__":
    unittest.main()
