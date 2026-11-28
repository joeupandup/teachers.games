"""Lessons v1.4 consumer parity and CK2 storage boundary."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from app.services.lesson_records import check, consumer_safety, format, store, text
from app.vendor.lesson_consumer_red import consumer_red
from app.vendor.lesson_text_reader import lesson_text_reader
import test_lesson_private_sources as private_sources


class PinnedConsumerTests(unittest.TestCase):
    def test_accepted_reference_vectors_and_runtime_pins(self):
        folder = Path(consumer_red.__file__).parent
        vectors = folder / "consumer-red-vectors.json"
        self.assertEqual(sha256(vectors.read_bytes()).hexdigest(),
                         "1c1e500b01e3b3db68575cd3fb26b23618100318f97fd1bf129752610f3a3a53")
        count, digest = consumer_red.run_vectors()
        self.assertEqual(count, 270)
        self.assertEqual(digest, "93f3a877a28383e68f03f19409b0082dd39c3517ce16a13a822637b53aeae9f2")
        self.assertEqual(consumer_red.POLICY, lesson_text_reader.POLICY)
        self.assertEqual(consumer_red.UNICODE, {
            key: lesson_text_reader.UNICODE[key] for key in consumer_red.UNICODE
        })

    def test_portal_marks_preserve_current_consumer_ids_and_paths(self):
        lesson = {
            **text.blank(), "title": "Line examples", "taught_in": "zh-TW",
            "cards": [{"word": "example.invalid", "meaning": "sample@example.invalid", "group": ""},
                      {"word": "網站example.org有圖", "meaning": "", "group": ""}],
            "meta": {"from": "example.org"},
        }
        self.assertEqual(consumer_safety.lesson_errors(lesson), {
            ("cards", 0, "meaning"): ["email"], ("cards", 1, "word"): ["link"],
        })
        del lesson["meta"]
        lesson["cards"][0]["word"] = "https://example.org"
        findings = check.checks(lesson)
        self.assertEqual([(mark["id"], mark["path"]) for mark in findings if mark["severity"] == "red"], [
            ("email", ["cards", 0, "meaning"]), ("link", ["cards", 0, "word"]), ("link", ["cards", 1, "word"]),
        ])

    def test_portable_checks_do_not_apply_teacher_policy(self):
        lesson = {**text.blank(), "title": "Story character", "cards": [
            {"word": "Alice in Wonderland", "meaning": "", "group": ""},
            {"word": "Call 0912345678", "meaning": "", "group": ""},
        ]}
        self.assertFalse(any(mark["severity"] == "red" for mark in check.checks(lesson)))
        self.assertIn("phone-number", {mark["id"] for mark in check.play_checks(lesson)})
        self.assertFalse(any(mark["id"] == "name-held" for mark in check.play_checks(lesson)))
        self.assertTrue(check.safety(lesson)["name_hold"])


class ConsumerPrivateStorageTests(unittest.TestCase):
    setUp = private_sources.LessonPrivateSourceTests.setUp
    request = private_sources.LessonPrivateSourceTests.request

    def test_shape_good_consumer_red_preserves_strict_private_record_and_raw_source(self):
        body = "LESSON\r\nTitle: Garden practice\r\nWORDS\r\n  example.org  \r\npear\r\nEND LESSON"
        saved = self.request("", {"text": body, "source": "teacher-notes"}, 201)
        self.assertTrue(saved["draft"])
        self.assertIsNone(saved["export_text"])
        selector = {"id": saved["public_id"]}
        with self.fx.db() as db:
            row = db.execute("SELECT * FROM game_cartridges WHERE public_id=?", (saved["public_id"],)).fetchone()
            version = db.execute("SELECT * FROM game_cartridge_versions WHERE cartridge_id=?", (row["id"],)).fetchone()
            self.assertEqual(version["format"], format.FORMAT)
            lesson = json.loads(version["content_json"])
            format.validate(lesson, "storedLesson")
            self.assertEqual(lesson["cards"][0]["word"], "example.org")
            self.assertEqual(lesson["meta"]["safety"]["result"], "checked")
            self.assertGreater(lesson["meta"]["safety"]["red"], 0)
            with self.assertRaises(store.LessonError) as refused:
                store.read_version(db, row)
            self.assertEqual(refused.exception.status, 403)
        opened = self.request("/open", selector, 200)
        self.assertEqual(opened["text"], body)
        self.assertEqual(opened["problems"], saved["problems"])
        self.assertTrue(opened["draft"])
        self.assertIsNone(opened["export_text"])
        self.request("/play", selector, 403)
        self.request("/preview", selector, 404)
        with self.fx.owner.get("/api/studio/my-lessons") as listing:
            card = listing.json["lessons"][0]
            self.assertTrue(card["draft"])
            self.assertNotIn("draft", card["summary"])

        fixed = self.request("/save", {**selector, "revision": 1, "text": body.replace("example.org", "plum")}, 200)
        self.assertFalse(fixed["draft"])
        self.assertIn("plum", fixed["export_text"])
        self.assertIn("plum", self.request("/open", selector, 200)["text"])

    def test_schema_red_preserves_only_private_editable_source(self):
        body = "LESSON\nTitle: Garden practice\nWORDS\nhttps://example.org\nEND LESSON"
        saved = self.request("", {"text": body}, 201)
        self.assertTrue(saved["draft"])
        self.assertEqual([mark["id"] for mark in saved["problems"] if mark["scope"] == "consumer"], ["link"])
        with self.fx.db() as db:
            row = db.execute("SELECT format FROM game_cartridge_versions").fetchone()
            self.assertEqual(row["format"], "cbg-lesson-draft/1")
        self.assertEqual(self.request("/open", {"id": saved["public_id"]}, 200)["text"], body)

    def test_teacher_red_and_name_hold_disallow_checked_text_export(self):
        for line, reason in (("Call 0912345678", "phone-number"), ("Mary Wang", "name-held")):
            with self.subTest(reason=reason):
                body = f"LESSON\nTitle: Garden practice\nWORDS\n{line}\nEND LESSON"
                checked = self.request("/check", {"text": body}, 200)
                self.assertIsNone(checked["export_text"])
                self.assertIn(reason, {mark["id"] for mark in checked["problems"]})
                saved = self.request("", {"text": body}, 201)
                self.assertIsNone(saved["export_text"])
                opened = self.request("/open", {"id": saved["public_id"]}, 200)
                self.assertIsNone(opened["export_text"])
                self.assertEqual(opened["text"], body)
