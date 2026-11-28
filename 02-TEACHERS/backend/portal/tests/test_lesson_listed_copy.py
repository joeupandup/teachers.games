"""Copy a reviewed listing into the current teacher's editable private lessons."""
import unittest

from tests import test_security_remediation as fixtures


RECORDS = "/api/community/lesson-records"
LESSON = """LESSON
Title: Fruit and garden words
WORDS: Orchard
apple
pear
peach
WORDS: Garden
lettuce
radish
carrot
TRUE OR FALSE: Fruit grows
Pears grow on trees | true
Pears grow under water | false
END LESSON"""


class ListedLessonCopyTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.teacher = self.fx.login("moderator")
        self.editor = self.fx.login("operator")
        self.fx.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=("en",))
        with self.fx.post(self.fx.owner, RECORDS, {"text": LESSON, "source": "teacher-notes", "ages": "7-9",
                                                  "level": "A1", "subject": "english"}) as original:
            self.assertEqual(original.status_code, 201)
            self.original = original.json["public_id"]
        proposal = {"id": self.original, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
                    "categories": ["food"], "credit": False}
        submitted = self.json(self.fx.owner, RECORDS + "/list", proposal, 200)
        self.public = {"public_id": submitted["public_id"], "version": submitted["version"]}
        self.json(self.editor, "/api/admin/lesson-reviews/action", {**self.public, "action": "list",
                   "read": True, "submission_id": submitted["submission_id"]}, 200)

    def json(self, client, path, body, status):
        with client.post(path, json=body, headers={"X-CSRF-Token": self.fx.csrf(client)}) as response:
            self.assertEqual(response.status_code, status, response.get_data(as_text=True))
            return response.get_json(silent=True)

    def copy(self, body, status=201, *, client=None):
        return self.json(client or self.teacher, RECORDS + "/copy-listed", body, status)

    def read(self, identifier):
        from app.services.lesson_records import store

        with self.fx.db() as db:
            row = self.fx.fetchone(db, "SELECT * FROM game_cartridges WHERE public_id=?", (identifier,))
            self.assertEqual(row["owner_id"], self.fx.ids["moderator"])
            return store.read_version(db, row)

    def test_full_and_selected_copies_strip_private_data_preserving_provenance_through_edits(self):
        entire = self.copy(self.public)
        self.assertNotEqual(entire["public_id"], self.original)
        lineage = {"based_on": {"id": self.public["public_id"].removeprefix("lesson-"), "version": 1}}
        all_items = self.read(entire["public_id"])
        self.assertEqual(len(all_items["cards"]), 6)
        self.assertEqual(all_items["meta"]["lineage"], lineage)
        self.assertEqual(all_items["meta"]["visibility"], "only-me")
        self.assertEqual(all_items["meta"]["safety"]["reviewed_by"], "nobody")
        self.assertFalse({"ages", "level", "subject", "from"} & all_items["meta"].keys())
        self.assertNotIn(self.original, repr(all_items))
        copied = self.copy({**self.public, "lines": ["cards/1", "cards/0"]})
        identifier = copied["public_id"]
        subset = self.read(identifier)
        self.assertEqual([card["word"] for card in subset["cards"]], ["apple", "pear"])
        self.assertEqual(subset["groups"], ["Orchard"])
        self.assertNotIn("true_false", subset)
        for revision, source, reply in ((1, "teacher-notes", "First repair the structure"),
                                        (2, "book-pages", LESSON)):
            with self.fx.post(self.teacher, RECORDS + "/save", {"id": identifier, "revision": revision,
                               "text": reply, "source": source}) as edited:
                self.assertEqual(edited.status_code, 200)
        edited = self.read(identifier)
        self.assertEqual(edited["meta"]["lineage"], lineage)
        self.assertEqual(edited["meta"]["source"]["made_from"], "book-pages")

    def test_reference_checks_and_incomplete_sections_keep_an_editable_draft(self):
        self.copy(self.public, 401, client=self.fx.anon)
        self.copy({**self.public, "version": 2}, 409)
        self.copy({**self.public, "public_id": self.original}, 404)
        for refs in ([], ["cards/99"], ["cards/0", "cards/0"], ["meta/0"]):
            self.copy({**self.public, "lines": refs}, 400)
        with self.teacher.post(RECORDS + "/copy-listed", json=self.public) as without_csrf:
            self.assertEqual(without_csrf.status_code, 400)
        partial = self.copy({**self.public, "lines": ["true_false/0/1"]})
        self.assertTrue(partial["draft"])
        with self.fx.post(self.teacher, RECORDS + "/open", {"id": partial["public_id"]}) as draft:
            self.assertEqual(draft.status_code, 200)
            self.assertIn("Pears grow under water", draft.json["text"])
            self.assertNotIn("Pears grow on trees", draft.json["text"])
        self.json(self.fx.owner, RECORDS + "/unlist", {"public_id": self.public["public_id"]}, 200)
        self.copy(self.public, 404)
