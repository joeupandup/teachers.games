"""Upload-to-discovery regressions using disposable accounts and original fixtures."""
import io
import json
import re
import sys
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        with self.fx.db() as db:
            self.categories = [dict(r) for r in db.execute(
                "SELECT id, slug, name FROM categories WHERE is_active=1 ORDER BY id LIMIT 2")]

    def submit(self, **changes):
        data = dict(title="Catalogue fixture", ingest_path="paste", html=fixtures.HTML,
                    action="publish", ownership_attested="1", licence_id=str(self.fx.licence),
                    categories=[str(c["id"]) for c in self.categories])
        data.update(changes)
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", data)
        self.assertEqual(response.status_code, 302, response.data[:400])
        return self.fx.game(int(response.location.split("/")[-2]))

    def cards(self, path, client=None):
        response = (client or self.fx.anon).get(path, follow_redirects=True)
        self.assertEqual(response.status_code, 200, response.data[:400])
        return re.findall(r'<a class="(?:game-card|catalog-card-main)" href="([^"]+)"', response.get_data(as_text=True))

    def assert_visible(self, game, visible=True):
        for route in ("/games", "/explore", "/@creator", "/teachers/creator",
                      "/categories/" + self.categories[0]["slug"]):
            with self.subTest(route=route):
                self.assertEqual("/games/" + game["slug"] in self.cards(route), visible)

    def test_every_ingestion_commits_before_appearing_without_thumbnail(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("index.html", fixtures.HTML)
        for title, extras in (
            ("Paste fixture", {}),
            ("ZIP fixture", dict(ingest_path="static_zip", html="", package=(io.BytesIO(archive.getvalue()), "game.zip"))),
            ("Folder fixture", dict(ingest_path="folder", html="", folder_paths=json.dumps(["Garden/index.html"]),
                                    project_files=(io.BytesIO(fixtures.HTML.encode()), "index.html"))),
            ("External fixture", dict(ingest_path="external", html="", external_url="https://example.com/classroom", runtime_type="external_launch")),
        ):
            with self.subTest(ingestion=title):
                game = self.submit(title=title, **extras)
                self.assertEqual(game["status"], "published")
                self.assertFalse(game["thumbnail_path"])
                with self.fx.db() as db:
                    version = db.execute("SELECT * FROM game_versions WHERE game_id=? AND version_number=?",
                                         (game["id"], game["current_version"])).fetchone()
                    self.assertIsNotNone(version)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM game_categories WHERE game_id=?", (game["id"],)).fetchone()[0], 2)
                if version["runtime_type"] == "hosted":
                    from app.storage_paths import resolve_under_game_version
                    source = resolve_under_game_version(version["html_path"], game["public_id"], version["version_number"])
                    self.assertEqual(source.read_bytes(), fixtures.HTML.encode())
                self.assert_visible(game)
                edit = self.fx.owner.get(f'/dashboard/games/{game["id"]}/edit')
                self.assertIn(b"Published \xc2\xb7 visible in All Games", edit.data)

    def test_review_message_matches_database_and_approval_immediately_exposes_game(self):
        self.fx.config.PUBLISH_MODE = "review"
        game = self.submit()
        self.assertEqual(game["status"], "pending_review")
        edit = self.fx.owner.get(f'/dashboard/games/{game["id"]}/edit')
        self.assertIn(b"submitted for review", edit.data)
        self.assertNotIn(b"Game published!", edit.data)
        self.assert_visible(game, False)
        self.fx.moderate(game, "published")
        self.assert_visible(game)

    def test_private_statuses_never_leak_to_public_catalogue_even_for_owner_or_staff(self):
        game = self.submit(action="draft")
        staff = self.fx.login("operator")
        for status in ("draft", "pending_review", "unpublished", "quarantined", "archived"):
            with self.fx.db() as db:
                db.execute("UPDATE games SET status=? WHERE id=?", (status, game["id"]))
            self.assert_visible(game, False)
            self.assertEqual(self.cards("/games", self.fx.owner), [])
            self.assertEqual(self.cards("/games", staff), [])
        response = self.fx.edit(game, "publish")
        self.assertEqual(response.status_code, 302)
        self.assert_visible(game)

    def test_public_game_cards_use_one_published_laurel_read_and_exclude_drafts(self):
        from app.services import recognition

        for index in range(4):
            self.fx.create_game(title=f"Public laurel fixture {index}")
        self.fx.create_game(title="Private laurel fixture", action="draft")
        self.submit(title="Public illustrated story fixture", creation_type="storybook")
        with patch.object(recognition, "fetchall", wraps=recognition.fetchall) as fetch:
            response = self.fx.anon.get("/api/library/catalogue?sort=newest")
            self.assertEqual(response.status_code, 200)
            cards = response.json["games"]
            self.assertEqual(len(cards), 5)
            self.assertEqual({card["laurel_pairs"] for card in cards}, {1})
            self.assertTrue(all(card["status"] == "published" for card in cards))
            for card in cards:
                self.assertFalse(set(card) & {"email", "seals", "owner_id", "published_games"})
            fetch.assert_called_once()
        self.fx.create_game(title="Public laurel fixture 4")
        cards = self.fx.anon.get("/api/library/catalogue?sort=newest").json["games"]
        self.assertEqual({card["laurel_pairs"] for card in cards}, {2})
        top = self.fx.anon.get("/api/library/suggest?q=laurel").json["games"]
        self.assertEqual(len(top), 5)
        self.assertTrue(all("laurel_pairs" not in card for card in top))

    def test_external_game_cards_identify_click_through_without_provider_urls(self):
        self.submit(title="Orchard external fixture", ingest_path="external", html="",
                    runtime_type="external_embed", external_url="https://example.com/orchard")
        for endpoint in ("/api/library/catalogue", "/api/library/suggest", "/api/studio/catalogue"):
            response = self.fx.anon.get(endpoint, query_string={"q": "orchard"})
            self.assertEqual(response.status_code, 200)
            card, = response.json["games"]
            self.assertIs(card["external"], True)
            self.assertNotIn("example.com", response.get_data(as_text=True))

    def test_failed_upload_does_not_claim_success_or_create_catalogue_rows(self):
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", dict(
            title="Failed upload", ingest_path="static_zip", action="publish", ownership_attested="1",
            licence_id=str(self.fx.licence), package=(io.BytesIO(b"not a ZIP"), "broken.zip")))
        self.assertNotEqual(response.status_code, 302)
        self.assertNotIn(b"Game published!", response.data)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_versions").fetchone()[0], 0)

    def test_partial_edit_preserves_categories_and_explicit_clear_is_supported(self):
        game = self.submit()
        self.assertEqual(self.fx.edit(game, "save", summary="Changed summary").status_code, 302)
        self.assert_visible(game)
        self.assertEqual(self.fx.edit(game, "save", categories_present="1").status_code, 302)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_categories WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
        self.assertIn("/games/" + game["slug"], self.cards("/games"))
        self.assertEqual(self.cards("/categories/" + self.categories[0]["slug"]), [])

    def test_search_matches_education_creator_and_categories_and_escapes_wildcards(self):
        game = self.submit(title="100%_fun", learning_objective="Explore tessellation", language_focus="Geometry")
        self.fx.create_game("Unrelated activity")
        with self.fx.db() as db:
            db.execute("UPDATE users SET display_name='Avery Educator' WHERE username='creator'")
        for query in ("%_", "tessellation", "Geometry", self.categories[0]["name"]):
            self.assertEqual(self.cards("/games?" + urlencode({"q": query})), ["/games/" + game["slug"]])
        self.assertEqual(len(self.cards("/games?q=Avery")), 2)
        page = self.fx.anon.get("/games?" + urlencode({"q": "<script>alert(1)</script>"}), follow_redirects=True)
        self.assertNotIn(b"<script>alert(1)</script>", page.data)
        self.assertIn(b"&lt;script&gt;", page.data)

    def populate(self, count=99):
        # Populate synthetic metadata directly for page-boundary tests; real
        # ingestion and version integrity are independently exercised above.
        original = self.submit(title="Paged 000", age_min="8", age_max="10", classroom_mode="Teams", language_focus="Mathematics")
        from app.services.security import iso
        with self.fx.db() as db:
            for n in range(1, count):
                cursor = db.execute("""INSERT INTO games(public_id,owner_id,slug,title,summary,status,licence_id,
                    age_band,classroom_mode,language_focus,created_at,updated_at,published_at,creation_type)
                    VALUES(?,?,?,?,?,'published',?,'8–10','Teams','Mathematics',?,?,?,'game')""",
                    (f"synthetic-{n}", self.fx.ids["creator"], f"paged-{n:03}", f"Paged {n:03}", "Synthetic fixture",
                     self.fx.licence, iso(), iso(), original["published_at"]))
                for cat in self.categories:
                    db.execute("INSERT INTO game_categories(game_id,category_id) VALUES(?,?)", (cursor.lastrowid, cat["id"]))
        return original

    def test_stable_bounded_pagination_across_catalogue_category_and_creator(self):
        original = self.populate()
        for route in ("/games?sort=newest", "/categories/" + self.categories[0]["slug"], "/@creator"):
            joiner = "&" if "?" in route else "?"
            first, second, third = [self.cards(route + f"{joiner}page={n}") for n in (1, 2, 3)]
            self.assertEqual([len(first), len(second), len(third)], [48, 48, 3])
            self.assertEqual(len(set(first + second + third)), 99)
            self.assertEqual(third[-1], "/games/" + original["slug"])
        profile = self.fx.anon.get("/@creator?page=3")
        self.assertIn(b"<strong>99</strong>", profile.data)
        self.assertEqual(self.cards("/games?sort=newest&page=999999999999999999"), self.cards("/games?sort=newest&page=3"))

    def test_combined_filters_and_pagination_links_keep_every_filter(self):
        original = self.populate(50)
        with self.fx.db() as db:
            db.execute("UPDATE games SET age_band='8–10' WHERE id=?", (original["id"],))
        filters = dict(q="Paged", category=self.categories[0]["slug"], type="game", age="8–10",
                       mode="Teams", subject="Math", creator="creator", sort="updated")
        response = self.fx.anon.get("/games?" + urlencode(filters))
        self.assertEqual(len(self.cards("/games?" + urlencode(filters))), 48)
        from html import unescape
        from urllib.parse import parse_qs, urlsplit
        links = re.findall(r'href="([^"]+)" rel="next"', response.get_data(as_text=True))
        self.assertEqual(len(links), 1)
        query = parse_qs(urlsplit(unescape(links[0])).query)
        self.assertEqual(query, {**{k: [v] for k, v in filters.items()}, "page": ["2"]})
        self.assertEqual(self.cards("/games?mode=Hybrid+Movement"), [])

    def test_updated_sort_and_multiple_categories_do_not_duplicate_games(self):
        older = self.submit(title="Older")
        newer = self.submit(title="Newer")
        with self.fx.db() as db:
            db.execute("UPDATE games SET updated_at='2099-01-01' WHERE id=?", (older["id"],))
        self.assertEqual(self.cards("/games?sort=updated"), ["/games/"+older["slug"], "/games/"+newer["slug"]])
        self.assertEqual(len(self.cards("/games?category=" + self.categories[0]["slug"])), 2)
        self.assertEqual(self.cards("/games?sort=DROP%20TABLE%20games"), self.cards("/games?sort=newest"))

    def test_pagination_markup_is_bounded_at_a_million_pages(self):
        from flask import render_template_string
        with self.fx.app.test_request_context("/games"):
            html = render_template_string("{% from '_macros.html' import pagination %}{{ pagination(500000,1000000,'public.explore') }}")
        self.assertLess(len(html), 2000)
        self.assertLessEqual(html.count("<a "), 10)
        self.assertIn('aria-current="page">500000', html)
        self.assertIn("page=1000000", html)

    def test_catalogue_responses_cannot_reuse_stale_private_html(self):
        for path in ("/games", "/explore", "/@creator"):
            response = self.fx.anon.get(path)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertIn("Cookie", response.headers["Vary"])
        game = self.submit()
        self.assert_visible(game)

    def test_discovery_oracles_and_seeded_page_coverage(self):
        from app.services.catalogue import discover_order, daily_seed
        from datetime import date
        self.assertEqual(daily_seed(date(2026, 9, 23)), "983141fb")
        self.assertEqual(discover_order([4, 9, 15], "00000000"), [15, 4, 9])
        self.assertEqual(discover_order([4, 9, 15], "00000001"), [4, 9, 15])
        self.assertEqual(discover_order([4, 9, 15], "00000002"), [9, 15, 4])
        self.assertEqual(discover_order(range(1, 30001), "00000000")[:6],
                         [7462, 21832, 563, 26317, 11831, 24977])
        self.populate(99)
        with self.fx.db() as db:
            ids = [row[0] for row in db.execute("SELECT id FROM games WHERE status='published'")]
            slugs = {row[0]: row[1] for row in db.execute("SELECT id,slug FROM games")}
        for seed in ("00000000", "00000001"):
            actual = sum((self.cards(f"/games?sort=discover&seed={seed}&page={page}")
                          for page in (1, 2, 3)), [])
            expected = ["/games/" + slugs[game_id] for game_id in discover_order(ids, seed)]
            self.assertEqual(actual, expected)

    def test_discovery_url_contract_and_compact_cards(self):
        first = self.submit(title="First game")
        self.submit(title="Second game")
        response = self.fx.anon.get("/games")
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response.location, r"^/games\?sort=discover&seed=[0-9a-f]{8}$")
        page = self.fx.anon.get(response.location)
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'class="catalog-grid"', page.data)
        self.assertIn(b'class="catalog-card-main"', page.data)
        self.assertIn(b'catalog-shuffle"', page.data)
        self.assertIn(b'name="seed"', page.data)
        self.assertIn(b'aria-label="Creations by', page.data)
        self.assertEqual(self.fx.anon.get("/explore").location.split("?")[0], "/explore")
        bad = self.fx.anon.get("/games?sort=discover&seed=%3Cscript%3E&q=First")
        self.assertEqual(bad.status_code, 302)
        self.assertNotIn("script", bad.location)
        self.assertIn("q=First", bad.location)
        self.assertIn("/games/" + first["slug"], self.cards("/games?sort=newest"))

    def test_creator_section_heading_counts_only_cards_on_the_page(self):
        self.populate(50)
        page = self.fx.anon.get("/@creator?page=1").get_data(as_text=True)
        self.assertRegex(page, r'class="creation-section-count">48</span>')
        self.assertRegex(page, r'creator-sections.*?<span>50</span>')

    def test_overlong_title_is_reported_without_saving_a_truncated_game(self):
        title = "T" * 121
        response = self.fx.post(self.fx.owner, "/dashboard/games/new", dict(
            title=title, ingest_path="paste", html=fixtures.HTML, action="publish",
            ownership_attested="1", licence_id=str(self.fx.licence)))
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Title must be 120 characters or fewer", response.data)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], 0)
        game = self.submit(title="Original title")
        response = self.fx.edit(game, "save", title=title)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Title must be 120 characters or fewer", response.data)
        self.assertEqual(self.fx.game(game["id"])["title"], "Original title")

    def test_open_counter_and_sound_hint_describe_actual_behavior(self):
        game = self.submit()
        before = self.fx.game(game["id"])["play_count"]
        page = self.fx.anon.get("/games/" + game["slug"] + "/play")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"If this game includes sound", page.data)
        self.assertEqual(self.fx.game(game["id"])["play_count"], before + 1)
        detail = self.fx.anon.get("/games/" + game["slug"])
        self.assertIn(b"1 open", detail.data)

    def test_second_anonymous_play_get_does_not_add_another_open(self):
        """The first anonymous play-page open adds one. The same browser must not add another."""
        game = self.submit(title="Open counter fixture")
        before = self.fx.game(game["id"])["play_count"]
        path = "/games/" + game["slug"] + "/play"
        first = self.fx.anon.get(path)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(self.fx.game(game["id"])["play_count"], before + 1)
        second = self.fx.anon.get(path)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.fx.game(game["id"])["play_count"], before + 1)


if __name__ == "__main__":
    unittest.main()
