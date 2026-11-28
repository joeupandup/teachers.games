"""PB-15 and PB-16 exercise generated policies and the disabled fallback."""
from datetime import timedelta
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests.test_security_gauntlet_w2d_authz import _AuthzApp


class PublicationFallbackTests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"
        self.publisher, self.clock, self.game, self.release = demo.setup(self, self.public, self.scratch)
        self.host = "https://portal.classboardgames.com"
        self.path = f"/cbg-fallback/r/{self.release}/"

    def activate(self):
        self.app.config["PUBLICATION_FALLBACK_ENABLED"] = True
        self.app.extensions["publication_keyring"] = self.publisher.signer
        (self.publisher.paths.control / "kill-log").touch()
        self.publisher.builder.fallback = True

    def fetch(self, name, **kwargs):
        return self.anon.get(self.path + name, base_url=self.host, **kwargs)

    def test_pb15_configured_and_unset_legacy_ancestors_omit_both_board_hosts(self):
        from unittest.mock import patch
        from app.services.player_security import frame_ancestor_sources

        with self.app.app_context(), patch.dict("os.environ", clear=True):
            self.app.config.pop("PUBLIC_BASE_URL", None)
            self.app.config["PLAYER_FRAME_ANCESTORS"] = ""
            self.assertEqual(frame_ancestor_sources(), ("'self'", self.host))
            self.app.config["PUBLIC_BASE_URL"] = "https://classboardgames.com/upload"
            self.app.config["PLAYER_FRAME_ANCESTORS"] = (
                "https://www.classboardgames.com:443, https://classboardgames.com, https://teachers.games")
            self.assertEqual(frame_ancestor_sources(), ("'self'", "https://teachers.games"))

    def test_pb15_canary_drift_and_redirect_close_additions(self):
        from app.services.publication.canary import DENIED, MARKER, VOICE, expected, inspect, install
        from app.services.publication.headers import BOARD, TABLE

        primary, alias = "https://play.example.test", "https://alias.example.test"
        self.publisher.paths.prepare()
        install(self.public, primary, alias)

        def fetch(origin, path, headers):
            if path in ("/", "/index.html"):
                return 200, TABLE["home"], b""
            name = path.removeprefix("/_canary/")
            if name in DENIED or headers.get("Host"):
                return 404, {}, b""
            result = expected(name, origin)
            if name == VOICE and headers.get("Origin") != BOARD[0]:
                result.pop("Access-Control-Allow-Origin")
            return 200, result, b""

        self.assertEqual(inspect(self.public, primary, alias, fetch=fetch), set())
        self.assertNotEqual(expected("entry.html", primary), expected("entry.html", alias))
        (self.public / ".htaccess").write_text("# drift")

        def redirected(origin, path, headers):
            if path == "/_canary/probe.php":
                return 302, {"Location": "/_canary/a.js"}, MARKER
            return fetch(origin, path, headers)

        self.publisher.checks = lambda: inspect(self.public, primary, alias, fetch=redirected)
        self.assertEqual(self.publisher.run(), "published")
        self.assertEqual(self.publisher.conditions, {"canary", "header-drift", "lesson-successor-unavailable"})
        self.assertFalse((self.public / "r" / self.release).exists())

    def test_s19_malformed_canary_response_does_not_stop_withdrawal(self):
        from http.client import BadStatusLine
        from app.services.publication.canary import inspect, install
        from app.services.publication.producer import _current

        primary, alias = "https://play.example.test", "https://alias.example.test"
        self.publisher.paths.prepare()
        install(self.public, primary, alias)
        self.assertEqual(self.publisher.run(), "published")
        self._post(self.admin, f"/admin/games/{self.game}/status", {"status": "unpublished"}).close()

        def malformed(*args):
            raise BadStatusLine("fixture")

        self.publisher.checks = lambda: inspect(self.public, primary, alias, fetch=malformed)
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        self.assertIn("canary", self.publisher.conditions)
        manifest, _ = _current(self.publisher.paths, self.publisher.signer)
        self.assertEqual(manifest["counts"]["listed"], 0)

    def test_pb16_fallback_requires_exact_host_manifest_and_current_eligibility(self):
        from app.db import get_db

        self.assertEqual(self.publisher.run(), "published")
        self.assertEqual(self.fetch("index.html").status_code, 404)
        self.activate()
        response = self.fetch("index.html")
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"frame-src {self.host}{self.path}inner/", response.headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors https://classboardgames.com https://www.classboardgames.com",
                      response.headers["Content-Security-Policy"])
        self.assertNotIn("Set-Cookie", response.headers)
        conditional = self.fetch("index.html", headers={"If-None-Match": response.headers["ETag"]})
        self.assertEqual(conditional.status_code, 304)
        self.assertEqual(conditional.headers["Content-Security-Policy"], response.headers["Content-Security-Policy"])
        for raw in ("%2e%2e", "..%2f..%2fplay-frame/fixture", "/index.html", "Index.html",
                    "roster.csv", "anything.map", "", "index.html/"):
            with self.subTest(raw=raw):
                denied = self.fetch(raw)
                self.assertEqual((denied.status_code, denied.data), (404, b"Not found.\n"))
                self.assertNotIn("Location", denied.headers)
        self.assertEqual(self.anon.get(self.path + "index.html", base_url="https://teachers.games").status_code, 404)
        self.anon.set_cookie("fixture", "signed-in", domain="portal.classboardgames.com")
        self.assertEqual(self.fetch("index.html").data, response.data)
        with get_db() as db:
            db.execute("UPDATE games SET current_version=99 WHERE id=?", (self.game,))
        self.assertEqual(self.fetch("index.html").data, response.data)
        (self.publisher.paths.control / "pause").touch()
        self.assertEqual(self.fetch("index.html").status_code, 404)
        (self.publisher.paths.control / "pause").unlink()
        (self.publisher.paths.control / "kill-log").unlink()
        self.assertEqual(self.fetch("index.html").status_code, 404)
        (self.publisher.paths.control / "kill-log").touch()
        with get_db() as db:
            db.execute("UPDATE users SET status='suspended' WHERE id=(SELECT owner_id FROM games WHERE id=?)",
                       (self.game,))
        self.assertEqual(self.fetch("index.html").status_code, 404)

    def test_s20_fallback_refuses_host_variants_methods_kills_and_unknown_releases(self):
        from app.db import get_db
        from app.services.publication.headers import release_headers
        from app.storage_paths import resolve_under_game_version
        import subprocess

        with get_db() as db:
            game = db.execute("SELECT * FROM games WHERE id=?", (self.game,)).fetchone()
            version = db.execute("SELECT * FROM game_versions WHERE game_id=?", (self.game,)).fetchone()
        entry = resolve_under_game_version(version["html_path"], game["public_id"], 1)
        assets = {"fixture.js": b"const test = 1;", "fixture.svg": b'<svg xmlns="http://www.w3.org/2000/svg"/>'}
        for name, payload in assets.items():
            (entry.parent / name).write_bytes(payload)
        _, release = demo.fixture_approval(self)
        self.path = f"/cbg-fallback/r/{release}/"
        self.activate()
        self.assertEqual(self.publisher.run(), "published")
        for host in ("PORTAL.CLASSBOARDGAMES.COM", "portal.classboardgames.com.", "portal.classboardgames.com:443"):
            self.assertEqual(self.fetch("index.html", environ_overrides={"HTTP_HOST": host}).status_code, 404, host)
        for method in ("POST", "OPTIONS", "DELETE"):
            self.assertEqual(self.anon.open(self.path + "index.html", method=method, base_url=self.host).status_code, 404)
        self.assertEqual(self.anon.get("/cbg-fallback/r/" + "0" * 64 + "/index.html", base_url=self.host).status_code, 404)
        tool = Path(demo.__file__).with_name("cbg-kill")
        roots = self.publisher.paths
        def kill(*statement):
            subprocess.run([tool, roots.public, roots.private, roots.control, *statement], check=True, timeout=15)

        kill("game", str(self.game))
        self.assertEqual(self.fetch("index.html").status_code, 404)
        kill("clear", "game", str(self.game), "Fixture complete")
        with get_db() as db:
            db.execute("UPDATE catalogue_listings SET state='blocked' WHERE game_id=?", (self.game,))
        self.assertEqual(self.fetch("index.html").status_code, 404)
        with get_db() as db:
            db.execute("UPDATE catalogue_listings SET state='approved' WHERE game_id=?", (self.game,))
        # Only the shell's fixture withdrawal moved the tree; restore it explicitly for the header check.
        moved, = (roots.control / "killed").glob(f"*/r/{release}")
        moved.rename(roots.public / "r" / release)
        for name, payload in assets.items():
            response = self.fetch(name)
            self.assertEqual((response.status_code, response.data), (200, payload))
            expected = release_headers(name, self.host + self.path, fallback=True)
            self.assertEqual({header: response.headers.get(header) for header in expected}, expected)

    def test_pb16_inner_policy_binds_signed_path_and_stays_plain(self):
        from app.services.publication.producer import _current

        self.activate()
        game, release = demo.lesson_game(self)
        self.assertEqual(self.publisher.run(), "published")
        _, docs = _current(self.publisher.paths, self.publisher.signer)
        record = next(record for record in docs["games"][0]["records"] if record["game_id"] == game)
        self.path = f"/cbg-fallback/r/{release}/"
        self.assertEqual(record["play"]["fallback_url"], self.host + self.path + "index.html")
        self.assertEqual(record["play"]["frame_allow"], "autoplay")
        inner = self.fetch("inner/help.html")
        self.assertEqual(inner.status_code, 200)
        self.assertNotIn("frame-ancestors", inner.headers["Content-Security-Policy"])
        # The integration and lesson contracts fix the board's box at allow-scripts; D101 does not reach it.
        self.assertEqual(inner.headers["Content-Security-Policy"].split(";", 1)[0], "sandbox allow-scripts")
        index = self.fetch("index.html").headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors", index)
        self.assertEqual(index.split(";", 1)[0], "sandbox allow-scripts")
        self.assertEqual(self.fetch("Inner/help.html").status_code, 404)


class BoardPathBoxTests(unittest.TestCase):
    """D101 gave games on Teachers.games' own servers their Submit buttons. The ClassBoardGames.com board path keeps
    the box its contracts fix (INTEGRATION-CONTRACT-V1.5, LESSON-CONTRACT-V1.4): allow-scripts and nothing else."""

    def test_the_board_paths_keep_allow_scripts_exactly(self):
        portal = Path(__file__).resolve().parents[1]
        table = json.loads((portal / "app/services/publication/headers.json").read_text(encoding="utf-8"))
        self.assertTrue(table["document"].startswith("sandbox allow-scripts; "), table["document"][:60])
        listing = (portal / "app/routes/publication.py").read_text(encoding="utf-8")
        self.assertIn('csp = (f"sandbox allow-scripts; default-src \'none\'; ', listing)
        review = (portal / "app/templates/admin/listing_review.html").read_text(encoding="utf-8")
        self.assertIn('sandbox="allow-scripts" referrerpolicy="no-referrer"', review)
        wrapper = (portal / "app/static/revival/lesson-wrapper.js").read_text(encoding="utf-8")
        self.assertIn("game.setAttribute('sandbox', 'allow-scripts');", wrapper)
        for text in (json.dumps(table), listing, review, wrapper):
            self.assertNotIn("allow-forms", text)
