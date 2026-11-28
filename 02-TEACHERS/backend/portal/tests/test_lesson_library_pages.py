"""Phase 4 coverage to collect with the library blueprint."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_security_remediation as fixtures


class LessonLibraryReadyPagesTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        with patch.object(fixtures.SecurityRemediationTests, "login", return_value=None):
            self.fixture.setUp()
        self.app = self.fixture.app
        self.client = self.fixture.anon
        self.sources = Path(self.fixture.tmp.name) / "ready-library"
        self.app.config["LESSON_READY_LIBRARY_DIR"] = self.sources

    def _write_source(self, identity, title, **content):
        source = {
            "format": "cbg-lesson/1", "format_revision": 0, "title": title, "taught_in": "en", "meanings_in": "",
            "ready": identity, "share": {"id": identity, "licence": "platform-terms", "made_from": "built-in",
                                         "made_with": "build"},
            "groups": [], "cards": [], "questions": [], "sentences": [],
            **content,
        }
        (self.sources / f"{identity}.json").write_text(json.dumps(source), encoding="utf-8")
        return source

    def test_standard_shelf_when_optional_sources_are_missing(self):
        home = self.client.get("/library?lang=en")
        self.assertEqual(home.status_code, 200)
        self.assertIn("Everyday questions", home.get_data(as_text=True))
        self.assertEqual(self.client.get("/library/ready/pairs/animals").status_code, 404)
        standard = self.client.get("/library/ready/standard/questions?lang=en").get_data(as_text=True)
        self.assertIn("17 things to ask", standard)
        self.assertIn("Play on a board", standard)
        self.assertNotIn("data-lesson-source-picture", standard)

    def test_library_rights_link_is_in_the_footer(self):
        response = self.client.get("/library?lang=en")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        before_footer, footer = page.split('<footer id="footer">', 1)
        self.assertNotIn("Lesson rights request", before_footer)
        self.assertIn('href="/library/rights?lang=en">Lesson rights request</a>', footer)
        self.assertEqual(self.client.get("/library/rights?lang=en").status_code, 200)

    def test_optional_source_pictures_are_available_on_the_library_page(self):
        from app.services.lesson_library import ready_sources

        self.sources.mkdir()
        waiting = self._write_source("starter.pairs.animals", "Animal pairs", pairs=[{"items": [
            {"left": "Cat", "right": {"emoji": "🐱"}},
            {"left": "Dog", "right": {"emoji": "🐶"}},
        ]}])
        ordinary = self._write_source("starter.quiz.animalfacts", "Animal facts", questions=[{
            "q": "How do birds fly?", "answer": "With wings", "wrong": ["With paws", "With fins"], "emoji": "🦉",
        }])
        self._write_source("starter.diagrams.house", "House parts", diagrams=[{
            "image": "drawn:diagram:house",
            "labels": [{"text": "Roof", "x": 45, "y": 22}, {"text": "Door", "x": 51, "y": 76}],
        }])
        home = self.client.get("/library?lang=en").get_data(as_text=True)
        self.assertIn("Animal pairs", home)
        self.assertIn("Animal facts", home)
        self.assertIn("House parts", home)

        picture_page = self.client.get("/library/ready/pairs/animals?lang=en").get_data(as_text=True)
        self.assertIn("🐱", picture_page)
        self.assertIn("needs its pictures and stays here", picture_page)
        self.assertNotIn("classboardgames.com/#lesson=", picture_page)
        self.assertNotIn("Play on a board", picture_page)
        self.assertIsNone(ready_sources.board_projection(waiting))

        drawing_page = self.client.get("/library/ready/diagrams/house?lang=en").get_data(as_text=True)
        self.assertIn('data-lesson-source-picture="drawn:diagram:house"', drawing_page)
        self.assertIn("Roof", drawing_page)
        self.assertIn("Door", drawing_page)
        self.assertNotIn("Play on a board", drawing_page)

        ordinary_page = self.client.get("/library/ready/quiz/animalfacts?lang=en").get_data(as_text=True)
        self.assertIn("🦉", ordinary_page)
        self.assertNotIn("needs its pictures and stays here", ordinary_page)
        projection = ready_sources.board_projection(ordinary)
        self.assertIsNotNone(projection)
        self.assertEqual(projection["questions"][0]["q"], ordinary["questions"][0]["q"])
        self.assertNotIn("emoji", projection["questions"][0])
        self.assertNotIn("ready", projection)

        with self.fixture.db() as db:
            self.assertEqual(self.fixture.fetchone(db, "SELECT COUNT(*) FROM game_cartridges")[0], 0)


class MyLessonsSearchTests(unittest.TestCase):
    SEARCH = "/api/community/lesson-records/search"

    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        with patch.object(fixtures.SecurityRemediationTests, "login", return_value=None):
            self.fixture.setUp()
        self.alice = self.fixture.login("creator")
        self.bob = self.fixture.login("moderator")

    def _post(self, client, path, **fields):
        with self.fixture.post(client, path, fields) as response:
            return response.status_code, response.get_json(silent=True)

    def _save(self, client, title):
        source = f"""LESSON
Title: {title}
Taught in: English
WORDS
apple
END LESSON"""
        code, record = self._post(client, "/api/community/lesson-records", source="teacher-notes", text=source)
        self.assertEqual(code, 201, record)
        return record

    def _search(self, client, query):
        return client.post(self.SEARCH, json={"query": query},
                           headers={"X-CSRF-Token": self.fixture.csrf(client)})

    def test_owner_scope_including_copies_and_archived_lessons(self):
        title = "Copper meadow notes"
        first = self._save(self.alice, title)
        second = self._save(self.alice, title)
        foreign = self._save(self.bob, title)
        code, _ = self._post(self.alice, "/api/community/lesson-records/archive",
                             id=first["public_id"], revision=first["revision"])
        self.assertEqual(code, 200)

        reply = self._search(self.alice, "Copper meadow")
        self.assertEqual(reply.status_code, 200, reply.get_data(as_text=True))
        self.assertEqual(reply.headers["Cache-Control"], "private, no-store")
        self.assertEqual([card["public_id"] for card in reply.json["active"]], [second["public_id"]])
        self.assertEqual([card["public_id"] for card in reply.json["archived"]], [first["public_id"]])
        self.assertNotIn(foreign["public_id"], reply.get_data(as_text=True))

        reply = self._search(self.bob, "Copper meadow")
        self.assertEqual([card["public_id"] for card in reply.json["active"]], [foreign["public_id"]])
        self.assertEqual(reply.json["archived"], [])
        self.assertEqual(self._search(self.fixture.anon, "Copper meadow").status_code, 401)
        self.assertEqual(self._post(self.bob, "/api/community/lesson-records/open", id=first["public_id"])[0], 404)
        self.assertEqual(self._search(self.alice, "apple").status_code, 200)
        self.assertEqual(len(self._search(self.alice, "apple").json["active"]), 1)

    def test_body_only_and_private_mandarin_search_avoids_shared_cache(self):
        from app.services.lesson_library import zhdict

        record = self._save(self.alice, "私有天氣筆記")
        within_session = {"X-CSRF-Token": self.fixture.csrf(self.alice)}
        self.assertEqual(self.alice.post(self.SEARCH, json={"query": "天氣"}).status_code, 400)
        self.assertEqual(self.alice.post(self.SEARCH + "?q=marker", json={"query": "天氣"},
                                         headers=within_session).status_code, 400)
        self.assertEqual(self.alice.post(self.SEARCH, json={"query": "天氣", "owner": "other"},
                                         headers=within_session).status_code, 400)
        before = zhdict._cached_tokens.cache_info()
        reply = self._search(self.alice, "私有天氣")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(zhdict._cached_tokens.cache_info(), before)
        self.assertEqual([card["public_id"] for card in reply.json["active"]], [record["public_id"]])
