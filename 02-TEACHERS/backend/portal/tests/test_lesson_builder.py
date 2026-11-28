"""Lesson builder: compact public search, live lesson links and atomic saving."""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

REVIVAL = Path(__file__).resolve().parents[1] / "app" / "static" / "revival"
LOCALES = ("en", "zh-TW", "zh-Hans", "es", "ru", "vi", "th", "ms-MY", "ko", "ja")


class LessonBuilderTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.other = self.fx.login("moderator")

    def describe(self, game, **fields):
        with self.fx.db() as db:
            for key, value in fields.items():
                self.fx.execute(db, f"UPDATE games SET {key}=? WHERE id=?", (value, game["id"]))
        return self.fx.game(game["id"])

    def save(self, client=None, **fields):
        return self.fx.post(client or self.fx.owner, "/api/community/lessons", {"title": "Animals warm-up", **fields})

    def folders(self):
        return self.fx.owner.get("/api/studio/my-folders").json["collections"]

    def test_compact_search_is_public_only_and_never_sends_pictures(self):
        public = self.describe(self.fx.create_game("Animal sounds"), summary="Match sounds to animals.",
                               description="Long " * 300, classroom_mode="Teams", thumbnail_path="uploads/x/thumb.png")
        self.fx.create_game("Animal secrets draft", action="draft")
        response = self.fx.anon.get("/api/library/lesson-search?q=animal")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertEqual([game["slug"] for game in response.json["games"]], [public["slug"]])
        row = response.json["games"][0]
        for key in ("thumbnail", "thumbnail_path", "avatar_url", "avatar_path", "avatar_key", "owner_id", "status"):
            self.assertNotIn(key, row)
        self.assertEqual(row["summary"], "Match sounds to animals.")
        self.assertLessEqual(len(row["about"]), 601)
        self.assertTrue(row["about"].endswith("…"))
        self.assertNotIn("secrets", json.dumps(response.json))
        self.assertEqual(response.json["filters"]["sort"], "popular")
        self.assertEqual(self.fx.anon.get("/api/library/lesson-search?mode=Teams").json["total"], 1)
        self.assertEqual(self.fx.anon.get("/api/library/lesson-search?q=animal&mode=Teams&sort=discover").json["filters"]["sort"],
                         "popular")

    def test_search_pages_follow_the_catalogue_order(self):
        games = [self.fx.create_game(f"Counting game {number}") for number in range(3)]
        # Opens disagree with the publish order, so "Most opened" cannot pass for "Newest".
        with self.fx.db() as db:
            for game, opens, published in zip(games, (50, 0, 10), ("2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z")):
                db.execute("UPDATE games SET play_count=?, published_at=? WHERE id=?", (opens, published, game["id"]))
        from app.services import lessons
        with mock.patch.object(lessons, "SEARCH_PAGE_SIZE", 2):
            first = self.fx.anon.get("/api/library/lesson-search?q=counting").json
            second = self.fx.anon.get("/api/library/lesson-search?q=counting&page=2").json
        self.assertEqual((first["total"], first["pages"], len(first["games"]), len(second["games"])), (3, 2, 2, 1))
        order = [game["slug"] for game in first["games"] + second["games"]]
        self.assertEqual(order, [games[0]["slug"], games[2]["slug"], games[1]["slug"]], "most opened first, also for typed searches")
        catalogue = self.fx.anon.get("/api/library/catalogue?q=counting&sort=popular").json
        self.assertEqual(order, [game["slug"] for game in catalogue["games"]])
        self.assertEqual(catalogue["pages"], 1)

    def test_lesson_links_keep_order_and_drop_everything_not_public(self):
        first, second = self.fx.create_game("Lesson first"), self.fx.create_game("Lesson second")
        draft = self.fx.create_game("Lesson hidden draft", action="draft")
        slugs = ",".join([second["slug"], "NOT valid!", first["slug"], draft["slug"], "missing-game", second["slug"]])
        response = self.fx.anon.get("/api/library/lesson?games=" + slugs)
        self.assertNotIn("Set-Cookie", response.headers)
        data = response.json
        self.assertEqual([game["slug"] for game in data["games"]], [second["slug"], first["slug"]])
        self.assertEqual((data["requested"], data["dropped"]), (4, 2))
        self.assertFalse(data["games"][0]["external"])
        self.assertNotIn("hidden draft", json.dumps(data))
        self.assertNotIn("owner_id", data["games"][0])
        self.fx.edit(first, "unpublish")
        self.assertEqual([game["slug"] for game in self.fx.anon.get("/api/library/lesson?games=" + slugs).json["games"]],
                         [second["slug"]])
        many = ",".join(f"game-{number}" for number in range(25))
        self.assertEqual(self.fx.anon.get("/api/library/lesson?games=" + many).json["requested"], 20)
        # The owner's own session sees exactly the same public lesson.
        self.assertEqual(self.fx.owner.get("/api/studio/lesson?games=" + draft["slug"]).json["games"], [])

    def test_lesson_pages_render_public_games_only_and_never_reflect_the_title(self):
        game = self.fx.create_game("Board warm-up")
        draft = self.fx.create_game("Unlisted secret", action="draft")
        response = self.fx.anon.get(f"/lessons/play?games={game['slug']},{draft['slug']}&title=%3Cscript%3Ealert(1)%3C/script%3E")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('content="noindex,follow"', html)
        self.assertIn("Board warm-up", html)
        self.assertNotIn("Unlisted secret", html)
        # The language switcher keeps the query only as escaped hidden fields.
        self.assertNotIn("<script>alert(1)", html)
        self.assertEqual(html.count("alert(1)"), html.count('name="title" value="&lt;script&gt;alert(1)&lt;/script&gt;"'))
        self.assertNotIn("alert(1)", html.split("<main", 1)[1].split("</main>", 1)[0])
        self.assertIn('href="/lessons?lang=en"', html)
        self.assertNotIn('property="og:title"', html)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        builder = self.fx.anon.get("/lessons?lang=zh-TW")
        self.assertEqual(builder.status_code, 200)
        self.assertIn('content="index,follow"', builder.get_data(as_text=True))
        # The page title in 國語, read from the catalogue: the 國語 word for "playlist" waits for the owner (K27).
        title = json.loads((REVIVAL / "locales" / "zh-TW.json").read_text(encoding="utf-8"))["Build a playlist"]
        self.assertNotEqual(title, "Build a playlist")
        self.assertIn(title, builder.get_data(as_text=True))
        self.assertIn('data-view="lessons"', builder.get_data(as_text=True))

    def test_lesson_player_may_frame_only_the_configured_player(self):
        game = self.fx.create_game()
        from app.routes import api_play
        with mock.patch.object(api_play, "player_origin", return_value="https://play.example"):
            csp = self.fx.anon.get("/lessons/play?games=" + game["slug"]).headers["Content-Security-Policy"]
            self.assertIn("frame-src 'self' https://play.example", csp)
            self.assertIn("frame-ancestors 'none'", csp)  # D101 follow-up: nothing frames the lesson player
            self.assertNotIn("https://play.example", self.fx.anon.get("/lessons").headers["Content-Security-Policy"])

    def test_saving_a_lesson_is_signed_in_csrf_checked_private_and_ordered(self):
        first, second = self.fx.create_game("Save first"), self.fx.create_game("Save second")
        own_draft = self.fx.create_game("Save own draft", action="draft")
        self.assertEqual(self.fx.owner.post("/api/community/lessons", data={"title": "x", "games": first["slug"]}).status_code, 400)
        self.assertEqual(self.save(self.fx.anon, games=first["slug"]).status_code, 401)
        response = self.save(games=",".join([second["slug"], own_draft["slug"], first["slug"], "missing-game"]),
                             subject="English / ESL", level="5–7 years", description="Based on “Unit 1” by creator.")
        self.assertEqual(response.status_code, 201, response.data[:300])
        self.assertEqual((response.json["games"], response.json["dropped"]), (2, 2))
        key = response.json["public_id"]
        folder = self.fx.owner.get("/api/studio/collections/" + key).json
        self.assertEqual((folder["visibility"], folder["kind"], folder["title"]), ("private", "collection", "Animals warm-up"))
        self.assertEqual([item["game"]["slug"] for item in folder["sequence"]], [second["slug"], first["slug"]])
        self.assertEqual((folder["subject"], folder["level"], folder["description"]),
                         ("English / ESL", "5–7 years", "Based on “Unit 1” by creator."))
        self.assertEqual(self.fx.anon.get("/api/library/collections/" + key).status_code, 404)
        self.assertEqual(self.other.get("/api/studio/collections/" + key).status_code, 404)
        with self.fx.db() as db:
            event = self.fx.fetchone(db, "SELECT meta_json FROM audit_events WHERE action='collection.lesson' AND entity_id=?", (key,))
        self.assertEqual(json.loads(event["meta_json"]), {"games": 2})
        # Another teacher's games keep their creator; the saver only owns the folder.
        saved = self.save(self.other, games=first["slug"])
        self.assertEqual(saved.status_code, 201)
        copy = self.other.get("/api/studio/collections/" + saved.json["public_id"]).json
        self.assertEqual(copy["sequence"][0]["game"]["username"], "creator")
        self.assertEqual(self.fx.game(first["id"])["owner_id"], self.fx.ids["creator"])

    def test_a_lesson_without_public_games_or_title_is_refused_and_leaves_nothing_behind(self):
        game = self.fx.create_game("Public but untitled lesson")
        draft = self.fx.create_game("Nothing public", action="draft")
        response = self.save(games=draft["slug"] + ",missing-game")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json["error"], "Add at least one public game to your playlist.")
        self.assertEqual(self.save(games=game["slug"], title=" ").status_code, 400)
        self.assertEqual(self.save(games=game["slug"], title="x" * 121).status_code, 400)
        self.assertEqual(self.folders(), [])

    def test_saving_is_atomic_when_an_item_fails(self):
        first, second = self.fx.create_game("Atomic first"), self.fx.create_game("Atomic second")
        from app.services import collections as folders
        real, calls = folders.save_item, []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise folders.CollectionError("This content is already in this folder.", 409)
            return real(*args, **kwargs)
        with mock.patch.object(folders, "save_item", flaky):
            response = self.save(games=first["slug"] + "," + second["slug"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.folders(), [])
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT COUNT(*) AS n FROM curriculum_items")["n"], 0)

    def test_about_and_creator_pages_carry_the_ethos_in_every_language(self):
        catalogs = {lang: json.loads((REVIVAL.parents[0] / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["messages"]
                    for lang in LOCALES}
        for lang in LOCALES:
            page = self.fx.anon.get("/about?lang=" + lang)
            self.assertEqual(page.status_code, 200, lang)
            html = page.get_data(as_text=True)
            for key in ("about.ethos.heading", "about.ethos.free", "about.point3.body"):
                expected = catalogs[lang][key]["value"].replace("'", "&#39;")
                self.assertIn(expected, html, (lang, key))
            self.assertIn('href="/lessons"', html)

    def test_every_lesson_phrase_exists_in_all_ten_catalogs(self):
        source = (REVIVAL / "lessons.js").read_text(encoding="utf-8")
        keys = set(re.findall(r"\b(?:T|text|A|toast)\('((?:\\'|[^'])+)'", source))
        for pair in re.findall(r"\? '([^']+)' : '([^']+)'", source):
            keys.update(pair)
        for label, hint in re.findall(r"\['[a-z]+', '[a-z]+', '([^']+)', '([^']+)'\]", source):
            keys.update((label, hint))
        keys.update(re.findall(r"'([A-Z][^']+)'", re.search(r"\['Free to find and play'[^\]]+\]", source).group(0)))
        keys = {key for key in keys if not re.fullmatch(r"[a-z-]+", key)}
        self.assertGreater(len(keys), 60)
        for lang in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(key for key in keys if key not in catalog), [], lang)


if __name__ == "__main__":
    unittest.main()
