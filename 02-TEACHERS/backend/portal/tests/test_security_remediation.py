"""Independent HTTP regressions for Grok leads and adjacent authorization gaps.

Fixtures use temporary SQLite/storage and real login/CSRF routes. No production
credentials or delivery services are used. This module also runs unchanged
against the preserved pre-import Portal to establish before/after evidence.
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
from unittest import mock


HTML = "<!doctype html><html><head></head><body><button>Play</button></body></html>"
PASSWORD = "LocalFixture!42Password"


def deflate_archive(payload, *, claimed_size=None, tail=b""):
    """One-member ZIP with internally matching local/CD metadata."""
    compressor = zlib.compressobj(wbits=-15)
    compressed = compressor.compress(payload) + compressor.flush() + tail
    size = len(payload) if claimed_size is None else claimed_size
    crc = zlib.crc32(payload[:size]) & 0xffffffff
    name = b"index.html"
    local = struct.pack("<4s5H3L2H", b"PK\x03\x04", 20, 0, 8, 0, 0,
                        crc, len(compressed), size, len(name), 0) + name + compressed
    cd = struct.pack("<4s6H3L5H2L", b"PK\x01\x02", 20, 20, 0, 8, 0, 0,
                     crc, len(compressed), size, len(name), 0, 0, 0, 0, 0, 0) + name
    end = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 1, 1, len(cd), len(local), 0)
    return local + cd + end


class BoundedArchiveInspectionTests(unittest.TestCase):
    def test_size_lie_cannot_force_unbounded_decompression_before_rejection(self):
        from app.services.game_validate import _read_inspected_member
        # A 2 MiB payload safely demonstrates an allocation that ignores the
        # claimed 64-byte boundary. No large-memory denial of service is run.
        archive = deflate_archive(b"A" * (2 * 1024 * 1024), claimed_size=64)
        sizes = []
        original = zipfile._get_decompressor
        class Meter:
            def __init__(self, delegate):
                self.delegate = delegate
            def __getattr__(self, name):
                return getattr(self.delegate, name)
            def decompress(self, data, max_length=0):
                value = self.delegate.decompress(data, max_length)
                sizes.append(len(value))
                return value
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            with mock.patch.object(zipfile, "_get_decompressor", side_effect=lambda *a: Meter(original(*a))):
                with self.assertRaises(zipfile.BadZipFile):
                    _read_inspected_member(zf, zf.infolist()[0])
        self.assertTrue(sizes, "probe must execute the actual decompressor")
        self.assertLessEqual(max(sizes), max(65, zipfile.ZipExtFile.MIN_READ_SIZE))

    def test_deflate_stream_tail_is_rejected_and_honest_stream_accepted(self):
        from app.services.game_validate import validate_zip_bytes, extract_zip_to
        payload = HTML.encode()
        self.assertTrue(validate_zip_bytes(deflate_archive(payload))["ok"])
        hidden = deflate_archive(payload, tail=b"<iframe src='https://example.invalid/'>")
        self.assertFalse(validate_zip_bytes(hidden)["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "output"
            with self.assertRaises(ValueError):
                extract_zip_to(hidden, dest)
            self.assertFalse(dest.exists())


class SecurityRemediationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cbg-remediation-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.environment = mock.patch.dict(os.environ, {
            "CBG_DEV": "1", "CBG_SKIP_DOTENV": "1", "CBG_ENVIRONMENT": "production",
            "SECRET_KEY": "local-security-verification-fixture-key-2026!",
            "STORAGE_ROOT": str(root / "storage"), "DATABASE_PATH": str(root / "db.sqlite3"),
            "DATABASE_URL": "", "BASE_PATH": "", "LEGACY_STORAGE_ROOTS": "",
            "PUBLIC_BASE_URL": "http://localhost", "PORTAL_ORIGIN": "http://localhost",
            "PLAYER_BASE_URL": "", "SESSION_COOKIE_SECURE": "0", "MAIL_ENABLED": "0",
            "TERMINAL_LAUNCH_ENABLED": "0", "TERMINAL_ORIGIN": "",
            "LAUNCH_HMAC_KEYRING": "", "LAUNCH_HMAC_ACTIVE_KID": "",
            "ADMIN_BOOTSTRAP_USERNAME": "", "ADMIN_BOOTSTRAP_EMAIL": "",
            "ADMIN_BOOTSTRAP_PASSWORD": "", "TRUST_PROXY": "0", "PUBLISH_MODE": "instant",
            "RATE_LOGIN_PER_IP": "100", "RATE_WINDOW_SECONDS": "900",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        previous_modules = {
            name: module for name, module in sys.modules.items()
            if name == "app" or name.startswith("app.")
        }
        def restore_modules():
            for name in tuple(sys.modules):
                if name == "app" or name.startswith("app."):
                    del sys.modules[name]
            sys.modules.update(previous_modules)
        self.addCleanup(restore_modules)
        for name in tuple(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        from app import create_app, config
        from app.db import get_db, execute, fetchone
        from app.services.security import hash_password, iso

        self.config = config
        self.db, self.execute, self.fetchone = get_db, execute, fetchone
        self.app = create_app()
        quiet_logger = mock.patch.object(self.app.logger, "disabled", True)
        quiet_logger.start()
        self.addCleanup(quiet_logger.stop)
        self.anon = self.app.test_client()
        self.ids = {}
        hashed = hash_password(PASSWORD)
        with self.db() as db:
            for name, role in (("creator", "teacher"), ("moderator", "moderator"), ("operator", "admin")):
                cur = execute(db, """INSERT INTO users
                    (username,email,password_hash,display_name,role,status,email_verified_at,
                     auth_version,created_at,updated_at)
                    VALUES (?,?,?,?,?,'active',?,1,?,?)""",
                    (name, f"{name}@example.invalid", hashed, name, role, iso(), iso(), iso()))
                self.ids[name] = cur.lastrowid
            self.licence = fetchone(db, "SELECT id FROM licences WHERE slug='cc-by-4'")["id"]
        self.owner = self.login("creator")

    def csrf(self, client):
        with client.get("/login"):
            pass
        with client.session_transaction() as state:
            return state["_csrf"]

    def post(self, client, path, data=None):
        return client.post(path, data={**(data or {}), "csrf_token": self.csrf(client)})

    def login(self, username):
        client = self.app.test_client()
        with self.post(client, "/login", {"login": username, "password": PASSWORD}) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get("/dashboard").status_code, 200)
        return client

    def game(self, game_id):
        with self.db() as db:
            return dict(self.fetchone(db, "SELECT * FROM games WHERE id=?", (game_id,)))

    def create_game(self, title="Security fixture", action="publish"):
        with self.post(self.owner, "/dashboard/games/new", {
            "title": title, "ingest_path": "paste", "html": HTML,
            "licence_id": str(self.licence), "action": action, "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:200])
        with self.db() as db:
            return dict(self.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))

    def edit(self, game, action, **extra):
        return self.post(self.owner, f"/dashboard/games/{game['id']}/edit", {
            "action": action, "title": game["title"], "licence_id": str(self.licence),
            "ownership_attested": "1", **extra,
        })

    def moderate(self, game, status):
        if not hasattr(self, "moderator"):
            self.moderator = self.login("moderator")
        with self.post(self.moderator, f"/admin/games/{game['id']}/status", {"status": status}) as response:
            self.assertEqual(response.status_code, 302)

    def assert_private(self, game):
        self.assertEqual(self.anon.get(f"/play-frame/{game['slug']}").status_code, 404)
        self.assertEqual(self.anon.get(f"/games/{game['slug']}/source").status_code, 404)

    def test_logout_revokes_copied_cookie_and_preserves_other_device(self):
        other = self.login("creator")
        name = self.app.config["SESSION_COOKIE_NAME"]
        copied = self.owner.get_cookie(name).value
        with self.post(self.owner, "/logout") as response:
            self.assertEqual(response.status_code, 302)
        replay = self.app.test_client()
        replay.set_cookie(name, copied)
        self.assertEqual(replay.get("/dashboard").status_code, 302)
        self.assertEqual(other.get("/dashboard").status_code, 200)

    def test_non_ascii_csrf_is_rejected_without_mutation_or_500(self):
        token = self.csrf(self.owner)
        for value in ("é", "\ufeff" + token, token + "\u200b"):
            with self.subTest(value_kind=len(value)):
                with self.owner.post("/settings/profile", data={
                    "csrf_token": value, "display_name": "UNAUTHORIZED CHANGE",
                }) as response:
                    self.assertEqual(response.status_code, 400)
        with self.db() as db:
            self.assertEqual(self.fetchone(db, "SELECT display_name FROM users WHERE id=?",
                                          (self.ids["creator"],))["display_name"], "creator")
        with self.post(self.owner, "/settings/profile", {"display_name": "Legitimate teacher"}) as response:
            self.assertEqual(response.status_code, 302)

    def test_lineage_does_not_disclose_withdrawn_parent_metadata(self):
        parent = self.create_game()
        with self.post(self.owner, f"/dashboard/games/{parent['id']}/remix-from") as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            child = dict(self.fetchone(db, "SELECT * FROM games WHERE parent_game_id=?", (parent["id"],)))
        with self.edit(child, "publish"):
            pass
        with self.edit(parent, "unpublish", title="WITHDRAWN-LINEAGE-CANARY"):
            pass
        page = self.anon.get(f"/games/{child['slug']}")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b"WITHDRAWN-LINEAGE-CANARY", page.data)

    def test_poisoned_playable_entry_cannot_read_outside_version(self):
        game = self.create_game()
        canary = self.config.STORAGE / "games" / game["public_id"] / "private-canary.txt"
        canary.write_text("LOCAL-FILE-READ-CANARY")
        with self.db() as db:
            self.execute(db, "UPDATE game_versions SET playable_entry=? WHERE game_id=?",
                         ("../private-canary.txt", game["id"]))
        with self.anon.get(f"/play-frame/{game['slug']}") as response:
            self.assertEqual(response.status_code, 404)
            self.assertNotIn(b"LOCAL-FILE-READ-CANARY", response.data)

    def test_malformed_deflate_returns_validation_error_and_creates_no_dest(self):
        from app.services.game_validate import validate_zip_bytes, extract_zip_to
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.html", HTML)
        valid = buffer.getvalue()
        self.assertTrue(validate_zip_bytes(valid)["ok"])
        broken = bytearray(valid)
        name_len, extra_len = struct.unpack_from("<HH", broken, 26)
        broken[30 + name_len + extra_len] = 0x07  # DEFLATE reserved BTYPE=3
        self.assertFalse(validate_zip_bytes(bytes(broken))["ok"])
        dest = Path(self.tmp.name) / "extract"
        with self.assertRaises(ValueError):
            extract_zip_to(bytes(broken), dest)
        self.assertFalse(dest.exists())

    def test_non_upload_body_is_bounded_before_csrf_parse(self):
        with self.anon.post("/login", data={"padding": "x" * (300 * 1024)}) as response:
            self.assertEqual(response.status_code, 413)

    def test_portal_substring_404_keeps_portal_csp(self):
        with self.anon.get("/unmatched/play-frame/example") as response:
            self.assertEqual(response.status_code, 404)
            self.assertIn("script-src 'self'", response.headers.get("Content-Security-Policy", ""))

    def test_creator_cannot_clear_moderator_quarantine(self):
        game = self.create_game()
        self.moderate(game, "quarantined")
        for action in ("publish", "unpublish", "archive"):
            with self.subTest(action=action), self.edit(game, action) as response:
                self.assertEqual(response.status_code, 403)
                self.assertEqual(self.game(game["id"])["status"], "quarantined")
                self.assert_private(game)
        # Owners can repair the content; only staff can release the restriction.
        with self.edit(game, "save", summary="Corrected description") as response:
            self.assertEqual(response.status_code, 302)
        with self.edit(game, "replace_code", ingest_path="paste", html=HTML + "<!--fixed-->") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.game(game["id"])["status"], "quarantined")
        self.moderate(game, "published")
        self.assertEqual(self.anon.get(f"/play-frame/{game['slug']}").status_code, 200)

    def test_published_replacement_requires_review_in_review_mode(self):
        self.config.PUBLISH_MODE = "review"
        game = self.create_game()
        self.assertEqual(game["status"], "pending_review")
        self.moderate(game, "published")
        with self.edit(game, "replace_code", ingest_path="paste", html=HTML + "<!--new version-->") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.game(game["id"])["status"], "pending_review")
        self.assert_private(game)
        self.moderate(game, "published")
        self.assertEqual(self.anon.get(f"/play-frame/{game['slug']}").status_code, 200)

    def test_rollback_cannot_publish_unreviewed_version_in_review_mode(self):
        self.config.PUBLISH_MODE = "review"
        game = self.create_game(action="draft")
        with self.edit(game, "replace_code", ingest_path="paste", html=HTML + "<!--v2-->"):
            pass
        self.moderate(game, "published")  # only current v2 reviewed
        with self.edit(game, "rollback", version_number="1") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.game(game["id"])["status"], "pending_review")
        self.assert_private(game)

    def test_instant_mode_replacement_and_rollback_stay_playable(self):
        game = self.create_game()
        with self.edit(game, "replace_code", ingest_path="paste", html=HTML + "<!--v2-->") as response:
            self.assertEqual(response.status_code, 302)
        with self.edit(game, "rollback", version_number="1") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.game(game["id"])["status"], "published")
        self.assertEqual(self.anon.get(f"/play-frame/{game['slug']}").status_code, 200)

    def test_suspension_permanently_revokes_existing_cookies(self):
        other = self.login("creator")
        admin = self.login("operator")
        for status in ("suspended", "active"):
            with self.post(admin, f"/admin/users/{self.ids['creator']}/status", {"status": status}) as response:
                self.assertEqual(response.status_code, 302)
        # Neither client sends a request while suspended: no lazy cookie cleanup.
        self.assertEqual(self.owner.get("/dashboard").status_code, 302)
        self.assertEqual(other.get("/dashboard").status_code, 302)
        self.assertEqual(self.login("creator").get("/dashboard").status_code, 200)
        self.assertEqual(admin.get("/dashboard").status_code, 200)

    def test_admin_missing_targets_and_invalid_actions_do_not_claim_success(self):
        admin = self.login("operator")
        with self.db() as db:
            before = self.fetchone(db, "SELECT COUNT(*) AS n FROM audit_events")["n"]
        for path, data in (
            ("/admin/users/999999/status", {"status": "suspended"}),
            ("/admin/games/999999/status", {"status": "quarantined"}),
        ):
            with self.post(admin, path, data) as response:
                self.assertEqual(response.status_code, 404)
        with self.db() as db:
            self.assertEqual(self.fetchone(db, "SELECT COUNT(*) AS n FROM audit_events")["n"], before)
        # A repeated legitimate update still succeeds, even if a database
        # driver reports changed rows rather than matched rows.
        for _ in range(2):
            with self.post(admin, f"/admin/users/{self.ids['creator']}/status", {"status": "active"}) as response:
                self.assertEqual(response.status_code, 302)
        game = self.create_game()
        with self.post(admin, f"/admin/games/{game['id']}/status", {"status": "misspelled"}) as response:
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.game(game["id"])["status"], "published")

    def test_https_preview_cookie_is_host_bound_and_legacy_cookie_cannot_authorize(self):
        import re
        self.app.config["SESSION_COOKIE_SECURE"] = True
        game = self.create_game(action="draft")
        page = self.owner.get(f"/games/{game['slug']}/play", base_url="https://localhost")
        bootstrap_url = re.search(r'<iframe[^>]+src="([^"]+)"', page.get_data(as_text=True), re.S).group(1)
        bootstrap = self.owner.get(bootstrap_url, base_url="https://localhost")
        self.assertEqual(bootstrap.status_code, 302)
        cookie = next((value for value in bootstrap.headers.getlist("Set-Cookie")
                       if "cbg_player_preview" in value), "")
        self.assertTrue(cookie.startswith("__Host-cbg_player_preview_v1="), cookie)
        for attr in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(attr, cookie)
        self.assertNotIn("Domain=", cookie)
        preview_path = bootstrap.headers["Location"]
        self.assertEqual(self.owner.get(preview_path, base_url="https://localhost").status_code, 200)
        copied = self.owner.get_cookie("__Host-cbg_player_preview_v1").value
        legacy = self.app.test_client()
        legacy.set_cookie("cbg_player_preview_v1", copied)
        self.assertEqual(legacy.get(preview_path, base_url="https://localhost").status_code, 404)
        self.assertEqual(self.owner.get("/dashboard", base_url="https://localhost").status_code, 200)

    def test_catalogue_search_matches_literal_wildcards(self):
        from urllib.parse import parse_qs, urlsplit
        for token, title, decoy in (("%", "Percent 100% game", "Percent 1000 game"),
                                    ("_", "Under_score game", "UnderXscore game"),
                                    ("!", "Bang! game", "Bang other game")):
            self.create_game(title=title)
            self.create_game(title=decoy)
            page = self.anon.get("/explore", query_string={"q": token})
            self.assertEqual(page.status_code, 302)
            location = urlsplit(page.headers["Location"])
            self.assertEqual(location.path, "/explore")
            self.assertEqual(parse_qs(location.query).get("q"), [token])
            page = self.anon.get(page.headers["Location"])
            self.assertEqual(page.status_code, 200)
            self.assertIn(title.encode(), page.data)
            self.assertNotIn(decoy.encode(), page.data)

    def test_new_mail_log_entries_omit_recipient_addresses_and_tokens(self):
        from app.services import mailer
        mailer._private_log("failed", "private-recipient@example.invalid", "Account verification",
                            "delivery token=TEST_UNDELIVERED_TOKEN")
        logged = (self.config.STORAGE / "logs/mail.log").read_text()
        self.assertNotIn("private-recipient", logged)
        self.assertNotIn("@example.invalid", logged)
        self.assertNotIn("TEST_UNDELIVERED_TOKEN", logged)
        self.assertIn("STATUS: failed", logged)
        self.assertIn("Account verification", logged)


if __name__ == "__main__":
    unittest.main()
