"""Search inside synthetic games, with title-first relevance and read-only files."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock
from urllib.parse import urlencode
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class GameContentSearchTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        from app.services import game_search_content
        self.content = game_search_content

    def upload(self, title="Greenhouse lab", html=None, files=None, **extra):
        fields = dict(title=title, ingest_path="paste", html=fixtures.HTML if html is None else html,
                      licence_id=str(self.fx.licence), action="publish", ownership_attested="1")
        if files:
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as zf:
                for name, value in files.items():
                    zf.writestr(name, value)
            fields.update(ingest_path="static_zip", html="", package=(io.BytesIO(archive.getvalue()), "lesson.zip"))
        fields.update(extra)
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", fields)
        self.assertEqual(response.status_code, 302, response.data[:600])
        return self.fx.game(int(response.location.split("/")[-2]))

    def results(self, query, client=None, **filters):
        response = (client or self.fx.anon).get("/api/library/catalogue?" + urlencode(dict(q=query, **filters)))
        self.assertEqual(response.status_code, 200, response.data[:400])
        return response.get_json()["games"]

    def slugs(self, query, **filters):
        return [row["slug"] for row in self.results(query, **filters)]

    def entry(self, game, number=1):
        from app.storage_paths import resolve_under_game_version
        with self.fx.db() as db:
            version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=? AND version_number=?", (game["id"], number))
        return resolve_under_game_version(version["html_path"], game["public_id"], number)

    def test_a_word_only_inside_html_finds_the_game_and_preserves_original_bytes(self):
        html = "<!doctype html><html><body><h1>Find the stomata</h1><p>Photosynthesis &amp; sunlight</p></body></html>"
        game = self.upload(html=html)
        entry = self.entry(game)
        before = hashlib.sha256(entry.read_bytes()).hexdigest()
        for query in ("stomata", "photosynthesis", "sunlight", "photosynthesis sunlight"):
            self.assertEqual(self.slugs(query), [game["slug"]])
        self.assertEqual(hashlib.sha256(entry.read_bytes()).hexdigest(), before)
        self.assertEqual(self.fx.owner.get(f'/download/{game["slug"]}.html').data, html.encode())
        self.assertEqual(self.slugs("missingvocabulary"), [])
        card = self.results("stomata")[0]
        self.assertNotIn("content", card)
        self.assertNotIn("html_path", card)
        self.assertNotIn("public_id", card)

    def test_inline_script_question_strings_unicode_and_accessible_labels_are_searchable(self):
        game = self.upload(html=r'''<!doctype html><html><head><style>.mechanismsecret{color:red}</style></head>
            <body><!-- commentsecret --><img alt="Chrysanthemum"><input placeholder="Answer botany">
            <script>const technicalsecret = 1; // hiddencommentsecret
            const questions = ['Orchid', '\u6578\u5b78', `Sunflower ${technicalsecret}`];</script>
            <script type="application/json">{"question":"Daffodil"}</script></body></html>''')
        for word in ("chrysanthemum", "botany", "orchid", "数学", "數學", "sunflower", "daffodil"):
            self.assertEqual(self.slugs(word), [game["slug"]], word)
        for word in ("technicalsecret", "commentsecret", "hiddencommentsecret", "mechanismsecret"):
            self.assertEqual(self.slugs(word), [], word)

    def test_zip_assets_include_local_javascript_json_csv_and_text(self):
        game = self.upload(files={
            "Lesson/index.html": "<!doctype html><html><body>Flowers<script src='questions.js'></script></body></html>",
            "Lesson/questions.js": "const prompts = ['Marigold', 'Rhododendron'];",
            "Lesson/data/questions.json": json.dumps({"technicalKeySecret": ["Hyacinth", "Camellia"]}),
            "Lesson/words.csv": "flower,meaning\naster,patience",
            "Lesson/lesson.txt": "Wisteria blossom",
            "Lesson/theme.css": ".privatecsssecret {color:red}",
        })
        for word in ("marigold", "rhododendron", "hyacinth", "camellia", "aster", "wisteria"):
            self.assertEqual(self.slugs(word), [game["slug"]], word)
        self.assertEqual(self.slugs("technicalKeySecret"), [])
        self.assertEqual(self.slugs("privatecsssecret"), [])

    def test_title_then_game_words_then_topics_for_default_and_explicit_sorts(self):
        title = self.upload(title="Orchid Explorer", html="<html><body>Plants</body></html>")
        body = self.upload(title="Garden Trail", html="<html><body>Orchid</body></html>")
        topic = self.upload(title="Botany Notes", language_focus="Orchid", summary="Orchid", learning_objective="Orchid", description="Orchid")
        expected = [title["slug"], body["slug"], topic["slug"]]
        for sort in (None, "discover", "newest", "popular", "title", "recommended"):
            self.assertEqual(self.slugs("orchid", **({"sort": sort} if sort else {})), expected, sort)

    def test_multiword_queries_can_span_title_game_text_and_topic(self):
        title = self.upload(title="Jungle Explorer", html="<html><body>Orchid</body></html>", language_focus="Botany")
        body = self.upload(title="Nature Trail", html="<html><body>Jungle Orchid Botany</body></html>")
        self.assertEqual(self.slugs("jungle orchid botany"), [title["slug"], body["slug"]])
        self.assertEqual(self.slugs("jungle orchid astronomy"), [])

    def test_unpublished_games_do_not_match_or_read_files_after_cache_warming(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>")
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        for status in ("draft", "pending_review", "unpublished", "quarantined", "archived"):
            with self.fx.db() as db:
                self.fx.execute(db, "UPDATE games SET status=? WHERE id=?", (status, game["id"]))
            with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Private file read")):
                for client in (self.fx.anon, self.fx.owner):
                    self.assertEqual(self.results("hydrangea", client), [], status)

    def test_current_version_changes_and_rollback_never_search_other_versions(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>")
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        original = self.entry(game).read_bytes()
        response = self.fx.edit(game, "replace_code", ingest_path="paste", html="<html><body>Magnolia</body></html>")
        self.assertEqual(response.status_code, 302, response.data[:400])
        self.assertEqual(self.slugs("hydrangea"), [])
        self.assertEqual(self.slugs("magnolia"), [game["slug"]])
        replacement = self.entry(game, 2).read_bytes()
        response = self.fx.edit(game, "rollback", version_number="1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        self.assertEqual(self.slugs("magnolia"), [])
        self.assertEqual(self.entry(game).read_bytes(), original)
        self.assertEqual(self.entry(game, 2).read_bytes(), replacement)

    def test_old_missing_version_pointer_matches_the_playable_fallback(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE games SET current_version=99 WHERE id=?", (game["id"],))
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])

    def test_subject_filter_and_classic_results_also_search_inside_the_game(self):
        game = self.upload(html="<html><body>Rhododendron</body></html>", language_focus="Phonics")
        self.assertEqual(self.slugs("rhododendron", subject="Phonics"), [game["slug"]])
        self.assertEqual(self.slugs("rhododendron", subject="Mathematics"), [])
        response = self.fx.anon.get("/games?q=rhododendron&classic=1", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(game["slug"].encode(), response.data)

    def test_linked_games_skip_files_and_keep_metadata_search(self):
        game = self.upload(title="Orchid External", ingest_path="external", html="", external_url="https://example.com/orchid", runtime_type="external_launch")
        with mock.patch.object(self.content, "_manifest", side_effect=AssertionError("External file inspection")):
            self.assertEqual(self.slugs("orchid"), [game["slug"]])

    def test_no_game_file_reads_when_browsing_without_search(self):
        self.upload(language_focus="Phonics")
        with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Unneeded file read")):
            self.assertEqual(len(self.results("")), 1)
            self.assertEqual(len(self.results("", subject="Phonics")), 1)

    def test_extractor_rejects_path_poisoning_symlinks_and_hardlinks(self):
        first = self.upload(title="First plot", html="<html><body>Azalea</body></html>")
        other = self.upload(title="Other plot", html="<html><body>Foxglove</body></html>")
        root, target = self.entry(first).parent, self.entry(other)
        (root / "linked.html").symlink_to(target)
        (root / "linked-dir").symlink_to(target.parent, target_is_directory=True)
        os.link(target, root / "hardlinked.html")
        def extracted(game):
            with self.fx.db() as db:
                version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=?", (game["id"],))
            return self.content.version_text(game["public_id"], version)
        self.assertNotIn("Foxglove", extracted(first))
        self.assertEqual(extracted(other), "")  # hardlinked files are excluded at both names
        (root / "hardlinked.html").unlink()
        self.assertIn("Foxglove", extracted(other))
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET html_path=? WHERE game_id=?", (str(target), first["id"]))
        self.assertEqual(extracted(first), "")
        with self.assertRaises(ValueError):
            with self.fx.db() as db:
                version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=?", (first["id"],))
            self.content.version_text(first["public_id"], version, strict=True)

    def test_search_uses_persisted_text_after_cache_clear_without_storage_reads(self):
        game = self.upload(title="Orchid Explorer", html="<html><body>Hydrangea</body></html>")
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        self.content._cached_text.cache_clear()
        with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Search read game files")):
            self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        self.entry(game).unlink()
        # Search is a saved version snapshot, not a per-request filesystem check.
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        self.assertEqual(self.slugs("orchid"), [game["slug"]])

    def test_extraction_limits_and_escaped_strings_are_bounded_without_execution(self):
        text = self.content.extract_text(r'''const q = ["Caf\u00e9", 'a\x73ter', `Rose ${window.location}`];
            // commentonlytoken
            const executeonlytoken = fetch('https://example.invalid/never-fetched');''', ".js")
        self.assertIn("Café", text)
        self.assertIn("aster", text)
        self.assertNotIn("window.location", text)
        self.assertNotIn("commentonlytoken", text)
        self.assertNotIn("executeonlytoken", text)
        self.assertLessEqual(len(self.content.extract_text("orchid " * 100_000, ".txt")), self.content.MAX_TEXT_CHARS)
        # Deep/malformed data cannot crash catalogue search.
        self.assertEqual(self.content.extract_text("[" * 2000, ".json"), "")
        game = self.upload(html="<html><body>Orchid</body></html>")
        root = self.entry(game).parent
        (root / "huge.txt").write_text("x" * 4096 + " beyondbudgettoken")
        with mock.patch.object(self.content, "MAX_FILE_BYTES", 4096), mock.patch.object(self.content, "MAX_GAME_BYTES", 5000):
            with self.fx.db() as db:
                version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=?", (game["id"],))
            self.assertNotIn("beyondbudgettoken", self.content.version_text(game["public_id"], version))
        self.assertEqual(self.slugs("orchid"), [game["slug"]])

    def test_more_than_64_games_search_without_extraction_or_file_inventory(self):
        games = [self.upload(title=f"Garden lesson {number}", html=f"<html><body>Hydrangea {number}</body></html>")
                 for number in range(70)]
        self.content._cached_text.cache_clear()
        with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Request-time extraction")), \
                mock.patch.object(self.content, "_manifest", side_effect=AssertionError("Request-time inventory")):
            response = self.fx.anon.get("/api/library/catalogue?q=hydrangea&sort=newest")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["total"], len(games))
            self.assertEqual(self.slugs("hydrangea 0"), [games[0]["slug"]])

    def test_legacy_backfill_is_explicit_idempotent_and_preserves_validation_and_bytes(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>")
        original = self.entry(game).read_bytes()
        with self.fx.db() as db:
            version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=?", (game["id"],))
            metadata = json.loads(version["validation_json"])
            metadata.pop(self.content.INDEX_KEY)
            raw = json.dumps(metadata)
            self.fx.execute(db, "UPDATE game_versions SET validation_json=? WHERE id=?", (raw, version["id"]))
        with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Implicit backfill")):
            self.assertEqual(self.slugs("hydrangea"), [])
        with self.fx.db() as db:
            plan = self.content.backfill(db, game_id=game["id"])
            self.assertEqual(plan["missing"], 1)
            self.assertEqual(plan["updated"], 0)
            self.assertEqual(self.fx.fetchone(db, "SELECT validation_json FROM game_versions WHERE id=?", (version["id"],))["validation_json"], raw)
            self.assertEqual(self.content.backfill(db, apply=True, game_id=game["id"])["updated"], 1)
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])
        with self.fx.db() as db:
            saved = json.loads(self.fx.fetchone(db, "SELECT validation_json FROM game_versions WHERE id=?", (version["id"],))["validation_json"])
            saved.pop(self.content.INDEX_KEY)
            self.assertEqual(saved, metadata)
            with mock.patch.object(self.content, "version_text", side_effect=AssertionError("Repeated backfill")):
                self.assertEqual(self.content.backfill(db, apply=True, game_id=game["id"])["updated"], 0)
        self.assertEqual(self.entry(game).read_bytes(), original)

    def test_republishing_a_legacy_version_indexes_before_it_becomes_public(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>", action="draft")
        with self.fx.db() as db:
            version = self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=?", (game["id"],))
            metadata = json.loads(version["validation_json"])
            metadata.pop(self.content.INDEX_KEY)
            self.fx.execute(db, "UPDATE game_versions SET validation_json=? WHERE id=?", (json.dumps(metadata), version["id"]))
        response = self.fx.edit(game, "publish", title=game["title"], licence_id=str(self.fx.licence))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.slugs("hydrangea"), [game["slug"]])

    def test_backfill_refuses_invalid_metadata_or_missing_original_entry(self):
        game = self.upload(html="<html><body>Hydrangea</body></html>")
        with self.fx.db() as db:
            self.fx.execute(db, "UPDATE game_versions SET validation_json='not json' WHERE game_id=?", (game["id"],))
        with self.assertRaises(ValueError):
            with self.fx.db() as db:
                self.content.backfill(db, apply=True, game_id=game["id"])
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT validation_json FROM game_versions WHERE game_id=?", (game["id"],))["validation_json"], "not json")
            self.fx.execute(db, "UPDATE game_versions SET validation_json='{}' WHERE game_id=?", (game["id"],))
        self.entry(game).unlink()
        with self.assertRaises(ValueError):
            with self.fx.db() as db:
                self.content.backfill(db, apply=True, game_id=game["id"])
