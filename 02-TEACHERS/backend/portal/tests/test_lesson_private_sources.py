"""D61 private sources, revisions, and checker separation."""
import json
import subprocess
import unittest
from pathlib import Path

from tests import test_security_remediation as fixtures

RECORDS = "/api/community/lesson-records"
SOURCE = "LESSON\nTitle: {title}\nWORDS\napple\npear\n{line}\nEND LESSON"


class LessonPrivateSourceTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()

    def request(self, suffix, fields, status, client=None):
        with self.fx.post(client or self.fx.owner, RECORDS + suffix, fields) as response:
            self.assertEqual(response.status_code, status, response.get_data(as_text=True))
            return response.get_json()

    def test_consumer_red_round_trips_exact_source_and_is_not_deliverable(self):
        raw = SOURCE.format(title="Fruit practice", line="  teacher@example.invalid  ")
        saved = self.request("", {"text": raw, "source": "teacher-notes"}, 201)
        self.assertTrue(saved["draft"])
        selector = {"id": saved["public_id"]}
        opened = self.request("/open", selector, 200)
        self.assertEqual(opened["text"], raw)
        self.assertEqual(opened["problems"], saved["problems"])
        mark = next(mark for mark in opened["problems"] if mark["scope"] == "consumer")
        self.assertEqual((mark["path"], mark["line"]), (["cards", 2, "word"], 6))
        self.request("/play", selector, 403)
        self.request("/open", selector, 404, self.fx.login("operator"))
        with self.fx.owner.get("/api/studio/my-lessons") as listing:
            self.assertTrue(listing.json["lessons"][0]["draft"])
        revision = {"id": saved["public_id"], "revision": 1}
        edited = SOURCE.format(title="Fruit practice", line="orange")
        fixed = self.request("/save", {**revision, "text": edited}, 200)
        self.assertFalse(fixed["draft"])
        self.request("/save", {**revision, "text": raw}, 409)
        self.assertEqual(self.request("/open", selector, 200)["text"], edited)
        self.request("/archive", {"id": saved["public_id"], "revision": 2}, 200)
        self.request("/delete", {"id": saved["public_id"], "revision": 3}, 200)
        with self.fx.db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM lesson_private_sources").fetchone())

    def test_unparsed_and_teacher_red_drafts_are_separate(self):
        missing = "One handwritten line\r\n  with leading spaces."
        blank = self.request("", {"text": missing}, 201)
        self.assertTrue(blank["draft"])
        opened = self.request("/open", {"id": blank["public_id"]}, 200)
        self.assertEqual(opened["text"], missing)
        text = SOURCE.format(title="Unit 3", line="Call 0912-345-678")
        saved = self.request("", {"text": text}, 201)
        self.assertFalse(saved["draft"])
        self.assertTrue(saved["title_advice"])
        self.assertTrue(any(mark["id"] == "phone-number" and mark["scope"] == "teacher"
                            for mark in saved["problems"]))
        from app.services.lesson_records import store
        with self.fx.db() as db:
            row = db.execute("SELECT * FROM game_cartridges WHERE public_id=?", (saved["public_id"],)).fetchone()
            lesson = store.read_version(db, row)
            self.assertEqual(lesson["title"], "Unit 3")
            current = store.delivery_review(db, row, lesson)
            self.assertTrue(any(mark["id"] == "phone-number" for mark in current["problems"]))

    def test_unreadable_source_at_the_bound_is_saved_and_past_it_is_refused(self):
        raw = "Z" * (256 * 1024)
        saved = self.request("", {"text": raw}, 201)
        self.assertTrue(saved["draft"])
        self.assertEqual(self.request("/open", {"id": saved["public_id"]}, 200)["text"], raw)
        self.request("", {"text": raw + "Z"}, 413)

    def test_false_positive_name_confirmation_is_exact_and_plausible_hits_stay_held(self):
        text = SOURCE.format(title="Fiction book", line="Alice in Wonderland")
        checked = self.request("/check", {"text": text}, 200)
        self.assertTrue(checked["name_dismissible"])
        self.assertTrue(checked["name_hold"])
        first = self.request("", {"text": text, "name_decision": checked["name_decision"]}, 201)
        self.assertFalse(first["name_hold"])
        selector = {"id": first["public_id"], "revision": 1}
        self.assertFalse(self.request("/open", {"id": first["public_id"]}, 200)["name_hold"])
        edit = self.request("/save", {**selector, "text": text + "\n", "name_decision": checked["name_decision"]}, 200)
        self.assertTrue(edit["name_hold"])
        plausible = SOURCE.format(title="Class practice", line="Mary Wang")
        held = self.request("", {"text": plausible, "names_confirmed": "1",
                                  "name_decision": checked["name_decision"]}, 201)
        self.assertTrue(held["name_hold"])
        self.assertFalse(held["name_dismissible"])

    def test_auth_csrf_and_closed_body_preserve_uniform_private_behavior(self):
        saved = self.request("", {"text": "A line to keep"}, 201)
        record = {"id": saved["public_id"]}
        self.request("/open", record, 401, self.fx.anon)
        self.request("/open", record, 404, self.fx.login("moderator"))
        self.request("/open", {**record, "extra": "bad"}, 400)
        self.request("/open?unused=1", record, 400)
        with self.fx.owner.post(RECORDS + "/open", data=record) as response:
            self.assertEqual(response.status_code, 400)

    def test_ls14_known_ordinary_lessons_all_save_without_safety_reds(self):
        fixture = Path(__file__).with_name("fixtures") / "lesson-safety-ordinary.json"
        lessons = json.loads(fixture.read_text(encoding="utf-8"))["lessons"]
        self.assertEqual(len(lessons), 32)
        for label, raw in lessons.items():
            with self.subTest(lesson=label):
                saved = self.request("", {"text": raw}, 201)
                unsafe = [m for m in saved["problems"] if m["scope"] in {"consumer", "teacher"}
                          and m["severity"] == "red"]
                self.assertEqual(unsafe, [])

    def test_ls14_titles_and_near_rule_lines_still_save(self):
        from app.services.lesson_records import check, text

        fixture = Path(__file__).with_name("fixtures") / "lesson-safety-ordinary.json"
        samples = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual(len(samples["titles"]), 30)
        for title in samples["titles"]:
            with self.subTest(title=title):
                reply = self.request("", {"text": SOURCE.format(title=title, line="orange")}, 201)
                self.assertFalse(any(mark["severity"] == "red" for mark in reply["problems"]))
        reds = {}
        for label, value in samples["near_rules"].items():
            ordinary = {**text.blank(), "title": "Sentence practice", "sentences": [
                {"text": value, "fills": [], "group": ""},
            ]}
            if label.startswith("B32"):
                ordinary["sentences"] = []
                ordinary["cards"] = [{"word": value, "meaning": "樹幹的幹", "group": ""}]
            classified = [mark["id"] for mark in check.safety(ordinary)["problems"]
                          if mark["scope"] in {"consumer", "teacher"} and mark["severity"] == "red"]
            if classified:
                reds[label] = classified
        self.assertEqual(reds, {})


class ConsumerDisplayFieldsTests(unittest.TestCase):
    def test_nested_display_fields_and_tile_runs_match_the_browser(self):
        from app.services.lesson_records import consumer_safety

        marker = "classroom@example.invalid"
        shown = {"title": "Classroom practice", "meta": {"from": marker},
                 "cards": [{"clue": marker, "also": [marker]}],
                 "true_false": [{"title": marker, "labels": {"true": marker, "false": "No"}}],
                 "pairs": [{"title": marker, "items": [{"left": "Flower", "right": {"text": marker}}]}],
                 "values": [{"unit": marker}], "stories": [{"extra": [marker]}],
                 "magnets": [{"tiles": ["www", ".example", ".invalid"]}]}
        expected = dict.fromkeys(("/cards/0/clue", "/cards/0/also/0", "/true_false/0/title",
                                  "/true_false/0/labels/true", "/pairs/0/title", "/pairs/0/items/0/right/text",
                                  "/values/0/unit", "/stories/0/extra/0"), ["email"])
        expected["/magnets/0/tiles/joined"] = ["link"]
        actual = {"/" + "/".join(map(str, path)): marks for path, marks in consumer_safety.lesson_errors(shown).items()}
        self.assertEqual(actual, expected)
        browser = subprocess.run(
            ["node", "--input-type=module", "-e", """
                import {readFileSync} from 'node:fs';
                import {consumerLessonErrors} from './app/static/revival/lesson-consumer-safety.mjs';
                console.log(JSON.stringify(consumerLessonErrors(JSON.parse(readFileSync(0, 'utf8')))));
            """], cwd=Path(__file__).resolve().parents[1], input=json.dumps(shown), text=True,
            capture_output=True, check=True, timeout=10,
        )
        self.assertEqual(json.loads(browser.stdout), expected)
