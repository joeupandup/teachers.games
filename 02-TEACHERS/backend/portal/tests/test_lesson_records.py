"""Phase 2 lesson record, text, checks, private routes and revision gates."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]
WORKSPACE = PORTAL.parents[2]
SHARED = WORKSPACE / "03-SHARED"
CONTRACT = SHARED / "contracts"
EXAMPLES = CONTRACT / "examples-lessons-v1.3"
SAMPLE = """LESSON
Title: Garden practice
WORDS: Fruit
apple
pear
PROMPTS
Which fruit do you like? | starter: I like…
END LESSON
"""
ROOT = "/api/community/lesson-records"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class RecordFormatTests(unittest.TestCase):
    def test_contract_examples_and_generated_round_trips(self):
        from app.services.lesson_records import format, text

        sources = []
        for path in sorted(EXAMPLES.glob("shape-*.json")):
            view = path.name.split(".")[-2]
            lesson = load(path)
            with self.subTest(example=path.name):
                format.validate(lesson, view)
                if view == "readyMadeLesson":
                    continue
                expected = format.game_view(lesson)
                self.assertEqual(text.read_text(text.to_text(lesson))["lessons"][0]["lesson"], expected)
                sources.append(expected)
        for index in range(500):
            lesson = {**deepcopy(sources[index % len(sources)]), "title": f"Garden practice {index}"}
            with self.subTest(index=index):
                self.assertEqual(text.read_text(text.to_text(lesson))["lessons"][0]["lesson"], lesson)

    def test_keys_match_independent_javascript_and_standard_cuts(self):
        from app.services.lesson_records import format, views

        documents = [format.game_view(load(path)) for path in sorted(EXAMPLES.glob("shape-*.json"))
                     if "readyMadeLesson" not in path.name]
        standard = load(EXAMPLES / "standard-lesson.readyMadeLesson.json")
        expected = load(EXAMPLES / "vector-standard-cuts.cutsVector.json")
        documents += [format.game_view(standard)]
        for index in range(200):
            documents.append({"format": format.FORMAT, "format_revision": 1.0, "title": f"𠀀 Garden {index}",
                              "taught_in": "en", "meanings_in": "", "groups": [],
                              "cards": [{"word": key, "meaning": "", "group": ""} for key in ("constructor", "__proto__")],
                              "sentences": [], "questions": []})
        javascript = """
          const fs = require('node:fs');
          const crypto = require('node:crypto');
          const canonical = value => {
            if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
            if (value && typeof value === 'object')
              return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}';
            return JSON.stringify(value);
          };
          const keys = JSON.parse(fs.readFileSync(0, 'utf8')).map(
            doc => 'l' + crypto.createHash('sha256').update(canonical(doc)).digest('hex').slice(0, 20));
          process.stdout.write(JSON.stringify(keys));
        """
        result = subprocess.run(["node", "-e", javascript], input=json.dumps(documents), text=True,
                                capture_output=True, check=True)
        self.assertEqual([format.lesson_key(doc) for doc in documents], json.loads(result.stdout))
        self.assertEqual(format.lesson_key(standard), "lc4817ac7ca5127c397ec")
        asks = views.ask_list(format.game_view(standard))[0]
        cuts = views.cuts(asks, "en")
        self.assertEqual(len(asks), 17)
        for key in ("keys", "gapped"):
            self.assertEqual(cuts[key], expected[key])
        self.assertEqual(cuts["different_word_count"], expected["different_words"])

    def test_markers_pictures_and_folded_topics(self):
        from app.services.lesson_records import check, text

        for marker in ("LESSON", "LESSON CHIP", "CHIP", "GAME CARTRIDGE", "CARTRIDGE",
                       "CONTENT PACK", "教學晶片", "遊戲卡匣"):
            reply = SAMPLE.replace("LESSON\n", marker + "\n", 1)
            result = check.inspect(reply)
            self.assertEqual(result["count"], 1, marker)
            self.assertTrue(text.to_text(result["lesson"]).endswith("END LESSON"))

        reply = "LESSON\nTitle: Test\nWORDS: Fruit\n" + "🍏" * 14 + "apple\nWORDS: fruit\npear\nDIAGRAM\nleaf\nEND LESSON"
        result = check.inspect(reply)
        self.assertEqual(result["lesson"]["groups"], ["Fruit"])
        self.assertEqual([row["group"] for row in result["lesson"]["cards"]], ["Fruit", "Fruit"])
        ids = [problem["id"] for problem in result["problems"]]
        self.assertEqual(ids.count("pictures-left-out"), 1)
        self.assertIn("diagram-left-out", ids)
        self.assertIn("topics-merged", ids)
        self.assertNotIn("🍏", json.dumps(result["lesson"], ensure_ascii=False))

    def test_strict_boundary_and_red_checks(self):
        from app.services.lesson_records import check, format, text

        for broken in ('{"a":NaN}', '{"a":Infinity}', '{"a":1e400}', '{"a":1,"a":2}', '{"a":"\\ud800"}'):
            with self.assertRaises(format.LessonFormatError, msg=broken):
                format.strict_parse(broken)
        sample = text.read_text(SAMPLE)["lessons"][0]["lesson"]
        doc = {**sample, "stories": [{"pages": ["a" * 60_000]}]}
        started = time.monotonic()
        with self.assertRaises(format.LessonFormatError):
            format.validate(doc)
        self.assertLess(time.monotonic() - started, 0.1)
        self.assertEqual(text.read_text(SAMPLE.replace("apple", "ap\U0001d173ple"))["lessons"][0]["lesson"]["cards"][0]["word"],
                         "apple")
        for broken, problem in (
            (SAMPLE.replace("apple", "\u2800"), "empty"),
            (SAMPLE.replace("apple", "a" + "\u0301" * 59), "format"),
            (SAMPLE.replace("I like…", "I like… | key: coat"), "key-not-in-text"),
            ("LESSON\nTitle: Empty\nEND LESSON", "nothing-to-ask"),
        ):
            reds = [item["id"] for item in check.inspect(broken)["problems"] if item["severity"] == "red"]
            self.assertIn(problem, reds)
        for doc, expected in (({**sample, "groups": ["Fruit", "fruit"]}, "duplicate-groups"),
                              ({**sample, "format_revision": 1e308}, "unreadable"),
                              ({**sample, "ready": "starter.colors.warm"}, "claims-ready-made")):
            self.assertIn(expected, {problem["id"] for problem in check.checks(doc)})

    def test_upgrade_keeps_sources_and_mandarin_sentence_tiles(self):
        from app.services.lesson_records import check, format, text, upgrade

        old_lesson = load(CONTRACT / "lesson-chip.schema.json")["examples"][0]
        standard = load(SHARED / "game-format" / "standard-lesson" / "standard-questions.json")
        outputs = (WORKSPACE / "02-TEACHERS" / "documentation" / "lesson-library-design-2026-11-14"
                   / "design" / "proto" / "out" / "prompt-check")
        old_lessons = [old_lesson, standard, *(load(path)["chip"] for path in sorted(outputs.glob("*.chip.json")))]
        self.assertEqual(len(old_lessons), 10)
        for lesson in old_lessons:
            original = deepcopy(lesson)
            upgraded, _ = upgrade.upgrade(lesson)
            game = format.game_view(upgraded)
            with self.subTest(lesson=lesson["title"]):
                self.assertEqual(lesson, original)
                self.assertEqual(upgrade.upgrade(lesson)[0], upgraded)
                format.validate(game)
                self.assertFalse([problem for problem in check.checks(game) if problem["severity"] == "red"])
                self.assertEqual(text.read_text(text.to_text(game))["lessons"][0]["lesson"], game)


class RecordRoutesTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def post(self, client, suffix, fields=None):
        with self.fx.post(client, ROOT + suffix, fields or {}) as response:
            return response.status_code, response.get_json(silent=True)

    def test_private_actions_revision_history_and_revoked_deletion(self):
        self.assertEqual(self.fx.anon.get("/make-a-lesson").status_code, 200)
        self.assertEqual(self.fx.anon.get("/dashboard/lessons").status_code, 302)
        for suffix in ("", "/check", "/open", "/save", "/archive", "/restore", "/delete", "/play"):
            self.assertEqual(self.post(self.fx.anon, suffix)[0], 401, suffix)
            with self.fx.owner.post(ROOT + suffix) as response:
                self.assertIn(response.status_code, {400, 403}, suffix)

        code, saved = self.post(self.fx.owner, "", {"text": SAMPLE, "source": "teacher-notes"})
        self.assertEqual(code, 201, saved)
        public_id = saved["public_id"]
        selector = {"id": public_id, "revision": 1}
        code, detail = self.post(self.fx.owner, "/open", selector)
        self.assertEqual((code, detail["source"], detail["summary"]["ask_count"]), (200, "teacher-notes", 1))
        self.assertEqual(self.fx.owner.get("/api/studio/cartridges/" + public_id).status_code, 404)
        self.assertEqual(self.post(self.fx.owner, "/delete", selector)[0], 409)

        code, second = self.post(self.fx.owner, "/save", {**selector, "text": SAMPLE.replace("Garden", "Fruit")})
        self.assertEqual((code, second["version"], second["revision"]), (200, 2, 2))
        self.assertEqual(self.post(self.fx.owner, "/save", {**selector, "text": SAMPLE})[0], 409)
        with self.fx.db() as db:
            versions = db.execute("SELECT * FROM game_cartridge_versions ORDER BY version_number").fetchall()
            self.assertEqual([row["format"] for row in versions], ["cbg-lesson/1", "cbg-lesson/1"])
            self.assertEqual([row["content_sha256"] for row in versions],
                             [hashlib.sha256(row["content_json"].encode()).hexdigest() for row in versions])
            self.assertEqual(json.loads(versions[0]["content_json"])["title"], "Garden practice")
        self.assertEqual(self.post(self.fx.owner, "/archive", {**selector, "revision": 2})[0], 200)
        self.assertEqual(self.post(self.fx.owner, "/delete", {**selector, "revision": 3})[0], 200)
        self.assertEqual(self.post(self.fx.owner, "/open", selector)[0], 404)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_cartridge_versions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_revocations WHERE kind='key'").fetchone()[0], 2)

    def test_rate_limit_precedes_owner_lock(self):
        with patch("app.routes.cartridges.check_rate_limit", return_value=(False, 1)), patch(
            "app.services.lesson_records.store.lock_owner", side_effect=AssertionError("rate limit after lock")
        ):
            self.assertEqual(self.post(self.fx.owner, "", {"text": SAMPLE})[0], 429)

    def test_historical_row_opens_without_rewriting_and_plays_for_legacy_helper(self):
        with self.fx.post(self.fx.owner, "/api/community/cartridges", {"text": SAMPLE.replace(
            "PROMPTS\nWhich fruit do you like? | starter: I like…\n", ""
        )}) as response:
            self.assertEqual(response.status_code, 201)
            public_id = response.get_json()["public_id"]
        with self.fx.db() as db:
            before = tuple(db.execute("SELECT content_json,content_sha256 FROM game_cartridge_versions").fetchone())
        code, opened = self.post(self.fx.owner, "/open", {"id": public_id})
        self.assertEqual(code, 200)
        self.assertTrue(opened["text"].startswith("LESSON\n"))
        code, payload = self.post(self.fx.owner, "/play", {"id": public_id})
        self.assertEqual((code, payload["cartridge"]["format"]), (200, "cbg-cartridge/1"))
        with self.fx.db() as db:
            after = tuple(db.execute("SELECT content_json,content_sha256 FROM game_cartridge_versions").fetchone())
        self.assertEqual(before, after)
