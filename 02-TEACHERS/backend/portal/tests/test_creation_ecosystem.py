"""Creation workflows on isolated synthetic accounts, database and storage."""
import hashlib
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class CreationEcosystemTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def submit(self, **changes):
        data = {"title": "Number explorer", "ingest_path": "external",
                "external_url": "https://claude.ai/artifact/example", "runtime_type": "external_launch",
                "creation_type": "simulation", "learning_objective": "Compare place values.",
                "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1"}
        data.update(changes)
        return self.fx.post(self.fx.owner, "/dashboard/games/new", data)

    def create(self, **changes):
        response = self.submit(**changes)
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:400])
        return self.fx.game(int(response.location.split("/")[-2]))

    def versions(self, game):
        with self.fx.db() as db:
            return [dict(v) for v in db.execute("SELECT * FROM game_versions WHERE game_id=? ORDER BY version_number", (game["id"],)).fetchall()]

    def test_url_publish_creates_listing_without_source_or_network_fetch(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("must not fetch")):
            game = self.create()
        version = self.versions(game)[0]
        self.assertEqual((version["runtime_type"], version["html_path"], version["file_count"]), ("external_launch", None, 0))
        self.assertFalse((self.fx.config.STORAGE / "games" / game["public_id"] / "v1").exists())
        detail = self.fx.anon.get("/games/" + game["slug"])
        self.assertEqual(detail.status_code, 200)
        self.assertIn(b"Compare place values.", detail.data)
        self.assertNotIn(b"View &amp; copy code", detail.data)
        play = self.fx.anon.get("/games/" + game["slug"] + "/play")
        self.assertIn(b'rel="noopener noreferrer"', play.data)
        self.assertNotIn(b"<iframe", play.data)
        self.assertNotIn("https://claude.ai", play.headers["Content-Security-Policy"])
        self.assertEqual(self.fx.game(game["id"])["play_count"], 1)

    def test_embed_is_sandboxed_with_exact_origin_and_always_visible_fallback(self):
        game = self.create(runtime_type="external_embed")
        play = self.fx.anon.get("/games/" + game["slug"] + "/play")
        self.assertIn(b'sandbox="allow-scripts allow-pointer-lock"', play.data)
        self.assertNotIn(b"allow-forms", play.data)  # another site's page keeps the stricter box (D101)
        self.assertIn(b"Open original", play.data)
        self.assertIn("frame-src 'self' https://claude.ai", play.headers["Content-Security-Policy"])
        self.assertNotIn(b"allow-same-origin", play.data)
        detail = self.fx.anon.get("/games/" + game["slug"])
        self.assertNotIn("https://claude.ai", detail.headers["Content-Security-Policy"])

    def test_rejects_unsafe_urls_without_rows_or_version_files(self):
        bad = ["javascript:alert(1)", "data:text/html,hello", "//claude.ai/a", "http://claude.ai/a",
               "https://localhost/a", "https://127.0.0.1/", "https://[::1]/", "https://2130706433/",
               "https://0x7f.1/", "https://user:password@claude.ai/a", "https://claude.ai:8080/a",
               "https://claude.ai\\@attacker.com/", "https://claude.ai/a\r\nX-Test: yes",
               "https://portal.classboardgames.com/login", "https://a.internal/a", "https://x.local/a",
               "https://claude.ai;script-src.evil.com/", "https://%31%32%37.0.0.1/", "https://claude.ai/" + "a"*2048]
        for url in bad:
            with self.subTest(url=url[:80]):
                response = self.submit(external_url=url)
                self.assertNotEqual(response.status_code, 302)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_versions").fetchone()[0], 0)

    def test_arbitrary_provider_allowed_and_known_provider_hostname_not_spoofed(self):
        from app.services.creations import public_creation_url, external_runtime
        url = public_creation_url(" https://Example.COM:443/my-game?x=1&y=2#play ")
        self.assertEqual(url, "https://example.com/my-game?x=1&y=2#play")
        runtime = external_runtime({"runtime_type": "external_launch", "external_url": "https://claude.ai.evil.com/game"})
        self.assertEqual(runtime["provider"], "claude.ai.evil.com")

    def test_bad_runtime_type_creation_type_and_mixed_inputs_are_rejected(self):
        for changes in ({"runtime_type": "hosted"}, {"creation_type": "<script>"},
                        {"html": fixtures.HTML}, {"learning_objective": "x" * 601},
                        {"package": (io.BytesIO(b"not a zip"), "game.zip")},
                        {"ingest_path": "paste", "html": fixtures.HTML}):
            with self.subTest(changes=list(changes)):
                self.assertNotEqual(self.submit(**changes).status_code, 302)

    def test_native_paste_ignores_blank_hidden_external_controls_without_javascript(self):
        game = self.create(ingest_path="paste", external_url="", html=fixtures.HTML)
        self.assertEqual(self.versions(game)[0]["runtime_type"], "hosted")
        self.assertEqual(self.fx.owner.get(f'/games/{game["slug"]}/play').status_code, 200)

    def test_drafts_are_private_and_csrf_and_ownership_are_enforced(self):
        game = self.create(action="draft")
        path = "/games/" + game["slug"]
        for route in (path, path + "/play", path + "/source", "/play-frame/" + game["slug"]):
            self.assertEqual(self.fx.anon.get(route).status_code, 404)
        self.assertEqual(self.fx.owner.get(path + "/play").status_code, 200)
        self.assertEqual(self.fx.game(game["id"])["play_count"], 0)
        self.assertEqual(self.fx.owner.post("/dashboard/games/new", data={"ingest_path": "external"}).status_code, 400)
        other = self.fx.login("moderator")
        response = self.fx.post(other, f'/dashboard/games/{game["id"]}/edit', {"action": "replace_code", "ingest_path": "external", "external_url": "https://example.com/new"})
        self.assertEqual(response.status_code, 404)

    def test_external_source_download_and_remix_unavailable_without_creating_rows(self):
        game = self.create()
        for path in (f'/games/{game["slug"]}/source', f'/download/{game["slug"]}.html', f'/download/{game["slug"]}.zip', f'/play-frame/{game["slug"]}'):
            self.assertEqual(self.fx.owner.get(path).status_code, 404)
        self.assertEqual(self.fx.post(self.fx.owner, f'/dashboard/games/{game["id"]}/remix-from').status_code, 404)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], 1)

    def test_hosted_external_versions_and_rollback_preserve_bytes_and_identity(self):
        game = self.fx.create_game()
        original = self.versions(game)[0]
        from app.storage_paths import resolve_under_game_version
        path = resolve_under_game_version(original["html_path"], game["public_id"], 1)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        edit = f'/dashboard/games/{game["id"]}/edit'
        payload = {"action": "replace_code", "ingest_path": "external", "external_url": "https://example.com/one", "runtime_type": "external_embed", "ownership_attested": "1"}
        self.assertEqual(self.fx.post(self.fx.owner, edit, payload).status_code, 302)
        self.assertEqual(self.fx.post(self.fx.owner, edit, {**payload, "external_url": "https://example.com/two"}).status_code, 302)
        versions = self.versions(game)
        self.assertEqual(len(versions), 3)
        self.assertEqual(versions[1]["external_url"], "https://example.com/one")
        self.assertEqual(original, versions[0])
        for number, needle in ((1, b"/play-frame/"), (2, b"https://example.com/one"), (3, b"https://example.com/two")):
            self.assertEqual(self.fx.post(self.fx.owner, edit, {"action": "rollback", "version_number": str(number)}).status_code, 302)
            self.assertIn(needle, self.fx.owner.get(f'/games/{game["slug"]}/play').data)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        self.assertEqual(self.fx.game(game["id"])["owner_id"], game["owner_id"])
        # Uploading native code after a URL version restores all native actions.
        response = self.fx.post(self.fx.owner, edit, {"action": "replace_code", "ingest_path": "paste", "html": fixtures.HTML, "ownership_attested": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.versions(game)[-1]["runtime_type"], "hosted")
        with self.fx.owner.get(f'/download/{game["slug"]}.html') as download:
            self.assertEqual(download.status_code, 200)

    def test_dashboard_download_follows_current_version(self):
        hosted = self.fx.create_game(title="Hosted dashboard fixture")
        linked = self.create(title="Linked dashboard fixture")
        hosted_link = f'/download/{hosted["slug"]}.html'
        linked_link = f'/download/{linked["slug"]}.html'

        listing = self.fx.owner.get('/dashboard/games').get_data(as_text=True)
        self.assertIn(f'href="{hosted_link}"', listing)
        self.assertNotIn(f'href="{linked_link}"', listing)

        edit = f'/dashboard/games/{hosted["id"]}/edit'
        response = self.fx.post(self.fx.owner, edit, {
            'action': 'replace_code', 'ingest_path': 'external',
            'external_url': 'https://example.com/dashboard-version',
            'runtime_type': 'external_launch', 'ownership_attested': '1',
        })
        self.assertEqual(response.status_code, 302)
        listing = self.fx.owner.get('/dashboard/games').get_data(as_text=True)
        self.assertNotIn(f'href="{hosted_link}"', listing)

        response = self.fx.post(self.fx.owner, edit, {
            'action': 'rollback', 'version_number': '1',
        })
        self.assertEqual(response.status_code, 302)
        listing = self.fx.owner.get('/dashboard/games').get_data(as_text=True)
        self.assertIn(f'href="{hosted_link}"', listing)
        with self.fx.owner.get(hosted_link) as download:
            self.assertEqual(download.status_code, 200)

    def test_age_inputs_keep_optional_values_and_server_range_checks(self):
        form = self.fx.owner.get('/dashboard/games/new').get_data(as_text=True)
        for field in ('age-min', 'age-max'):
            control = form.split(f'id="{field}"', 1)[1].split('>', 1)[0]
            self.assertIn('type="number"', control)
            self.assertIn('min="0" max="150" step="1"', control)
            self.assertIn('value=""', control)
        self.assertNotIn('<option value="150"', form)

        def submit(title, minimum, maximum):
            return self.fx.post(self.fx.owner, '/dashboard/games/new', {
                'title': title, 'ingest_path': 'paste', 'html': fixtures.HTML,
                'licence_id': str(self.fx.licence), 'action': 'publish',
                'ownership_attested': '1', 'age_min': minimum, 'age_max': maximum,
            })

        for title, minimum, maximum in (
            ('Missing upper age', '7', ''),
            ('Reversed age range', '12', '7'),
            ('Too high age range', '0', '151'),
        ):
            with self.subTest(title=title):
                response = submit(title, minimum, maximum)
                self.assertEqual(response.status_code, 200)
                with self.fx.db() as db:
                    self.assertIsNone(db.execute('SELECT id FROM games WHERE title=?', (title,)).fetchone())

        response = submit('Ages seven to twelve', '7', '12')
        self.assertEqual(response.status_code, 302)
        game_id = int(response.location.split('/')[-2])
        game = self.fx.game(game_id)
        self.assertEqual(game['age_band'], '7–12 years')
        edit = self.fx.owner.get(f'/dashboard/games/{game_id}/edit').get_data(as_text=True)
        self.assertIn('value="7"', edit.split('id="age-min"', 1)[1].split('>', 1)[0])
        self.assertIn('value="12"', edit.split('id="age-max"', 1)[1].split('>', 1)[0])

        response = submit('No age range', '', '')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.fx.game(int(response.location.split('/')[-2]))['age_band'], '')

        with self.fx.db() as db:
            db.execute('UPDATE games SET age_band=? WHERE id=?', ('Grade 3', game_id))
        edit = self.fx.owner.get(f'/dashboard/games/{game_id}/edit').get_data(as_text=True)
        self.assertIn('Grade 3', edit)
        for field in ('age-min', 'age-max'):
            self.assertIn('value=""', edit.split(f'id="{field}"', 1)[1].split('>', 1)[0])
        self.assertEqual(self.fx.edit(game, 'save', age_min='', age_max='').status_code, 302)
        self.assertEqual(self.fx.game(game_id)['age_band'], 'Grade 3')

    def test_review_gate_reapplies_to_url_changes_and_quarantine_cannot_be_removed(self):
        game = self.create()
        self.fx.config.PUBLISH_MODE = "review"
        path = f'/dashboard/games/{game["id"]}/edit'
        data = {"action": "replace_code", "ingest_path": "external", "external_url": "https://example.com/changed", "ownership_attested": "1"}
        self.assertEqual(self.fx.post(self.fx.owner, path, data).status_code, 302)
        self.assertEqual(self.fx.game(game["id"])["status"], "pending_review")
        with self.fx.db() as db:
            db.execute("UPDATE games SET status='quarantined' WHERE id=?", (game["id"],))
        self.assertEqual(self.fx.post(self.fx.owner, path, data).status_code, 302)
        self.assertEqual(self.fx.game(game["id"])["status"], "quarantined")
        self.assertEqual(self.fx.post(self.fx.owner, path, {"action": "publish", "title": game["title"], "ownership_attested": "1"}).status_code, 403)

    def test_discovery_filters_and_both_creator_routes_show_grouped_creations(self):
        self.create()
        self.fx.create_game("Native maths game")
        response = self.fx.anon.get("/explore?type=simulation", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Number explorer", response.data)
        self.assertNotIn(b"Native maths game", response.data)
        for route in ("/@creator", "/teachers/creator"):
            page = self.fx.anon.get(route)
            self.assertEqual(page.status_code, 200)
            self.assertIn(b'id="creations-game"', page.data)
            self.assertIn(b'id="creations-simulation"', page.data)

    def test_theme_is_saved_atomically_and_rendered_with_safe_css(self):
        colours = {"background": "#f0eadb", "accent": "#a43562", "card": "#ffffff", "text": "#18324A"}
        data = {"display_name": "A teacher", "bio": "We learn together.", **{"theme_"+k:v for k,v in colours.items()}}
        self.assertEqual(self.fx.post(self.fx.owner, "/settings/profile", data).status_code, 302)
        with self.fx.db() as db:
            before = dict(db.execute("SELECT * FROM users WHERE id=?", (self.fx.ids["creator"],)).fetchone())
        theme = json.loads(before["profile_theme"])
        self.assertEqual(theme["text"], "#18324a")
        response = self.fx.anon.get("/@creator")
        self.assertIn(b"--profile-background:#f0eadb", response.data)
        self.assertIn(b"--profile-button-text:#ffffff", response.data)
        bad = {**data, "display_name": "Must not save", "theme_card": "#fff;background:url(https://evil.com)"}
        self.assertEqual(self.fx.post(self.fx.owner, "/settings/profile", bad).status_code, 400)
        with self.fx.db() as db:
            after = dict(db.execute("SELECT * FROM users WHERE id=?", (self.fx.ids["creator"],)).fetchone())
        self.assertEqual(before, after)
        # Old clients omitting colour fields retain the saved theme.
        self.assertEqual(self.fx.post(self.fx.owner, "/settings/profile", {"display_name": "Still me", "bio": "Hello"}).status_code, 302)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT profile_theme FROM users WHERE id=?", (self.fx.ids["creator"],)).fetchone()[0], before["profile_theme"])

    def test_corrupt_saved_theme_or_url_cannot_inject_css_or_active_links(self):
        game = self.create(runtime_type="external_embed")
        with self.fx.db() as db:
            db.execute("UPDATE users SET profile_theme=? WHERE id=?", ('{"card":"red; background:url(https://evil.com)"}', self.fx.ids["creator"]))
            db.execute("UPDATE game_versions SET external_url=? WHERE game_id=?", ("javascript:alert(1)", game["id"]))
        page = self.fx.anon.get("/@creator")
        self.assertNotIn(b"evil.com", page.data)
        play = self.fx.anon.get(f'/games/{game["slug"]}/play')
        self.assertIn(b"This link is unavailable", play.data)
        self.assertNotIn(b"<iframe", play.data)
        self.assertNotIn(b"javascript:", play.data)

    def test_contrast_reference_values_and_button_text(self):
        from app.services.profile_theme import contrast, button_text
        self.assertAlmostEqual(contrast("#000000", "#ffffff"), 21)
        self.assertAlmostEqual(contrast("#777777", "#ffffff"), 4.478, places=3)
        for colour in ("#ffffff", "#000000", "#887766", "#00ccaa", "#d44a91"):
            self.assertGreaterEqual(contrast(colour, button_text(colour)), 4.5)

    def test_additive_migration_is_repeatable_and_preserves_existing_rows(self):
        from app.migrations import _m011_creation_ecosystem
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY, password_hash TEXT, role TEXT); INSERT INTO users VALUES(9,'kept-hash','teacher'); CREATE TABLE games(id INTEGER PRIMARY KEY, owner_id INTEGER, current_version INTEGER); INSERT INTO games VALUES(3,9,2); CREATE TABLE game_versions(id INTEGER PRIMARY KEY, html_path TEXT); INSERT INTO game_versions VALUES(4,'games/old/v1/index.html'),(5,'games/old/v2/index.html');")
        _m011_creation_ecosystem(db)
        _m011_creation_ecosystem(db)
        self.assertEqual(db.execute("SELECT * FROM users").fetchone(), (9, "kept-hash", "teacher", "{}"))
        self.assertEqual(db.execute("SELECT * FROM games").fetchone(), (3, 9, 2, "game", ""))
        self.assertEqual(db.execute("SELECT * FROM game_versions").fetchall(), [(4, "games/old/v1/index.html", "hosted", ""), (5, "games/old/v2/index.html", "hosted", "")])


if __name__ == "__main__":
    unittest.main()
