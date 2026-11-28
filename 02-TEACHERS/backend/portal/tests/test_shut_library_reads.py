"""A shut lesson library must not answer through the preview or a profile link."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class ShutLibraryReadTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_shut_library_does_not_return_listed_preview_or_creator_url(self):
        from app.services.lesson_library import search

        public_id = "lesson-" + "ab" * 16
        lesson = {
            "title": "Listed animals", "taught_in": "en", "meanings_in": "en",
            "questions": [], "sentences": [], "cards": [],
        }

        def read_public(db, asked, *, for_play=False):
            self.assertEqual(asked, public_id)
            self.assertTrue(for_play)
            return {"id": public_id, "title": lesson["title"], "lesson": lesson}

        def attributed(db, owner_id):
            return [{"public_id": public_id, "title": lesson["title"]}]

        config = self.fx.config
        with mock.patch.object(config, "CLEAN_INSTANCE", True), \
             mock.patch.object(config, "CLEAN_LESSONS_OPEN", True), \
             mock.patch.object(config, "CLEAN_LESSON_LIBRARY_OPEN", False), \
             mock.patch.object(config, "CLEAN_GAME_PARTY_OPEN", False), \
             mock.patch.object(search, "read_public", read_public), \
             mock.patch.object(search, "attributed_lessons", attributed):
            self.assertTrue(self.fx.app.config["LESSONS_ENABLED"])
            self.assertEqual(self.fx.owner.get("/library/lesson/" + public_id).status_code, 404)
            preview = self.fx.post(self.fx.owner, "/api/community/lesson-records/preview",
                                   {"public_id": public_id})
            self.assertEqual(preview.status_code, 404)
            self.assertNotIn(b"Listed animals", preview.data)
            for path in ("/api/studio/creators/creator", "/api/library/creators/creator"):
                body = self.fx.owner.get(path).get_data(as_text=True)
                self.assertNotIn("/library/lesson/", body, path)


if __name__ == "__main__":
    unittest.main()
