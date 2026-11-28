"""Revocation and visibility changes apply to an already-built search generation."""
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_security_remediation as fixtures


class PublicLessonVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)

    def post(self, client, path, body):
        return client.post(path, json=body, headers={"X-CSRF-Token": self.fixture.csrf(client)})

    def test_account_visibility_revokes_old_share_and_masks_active_index(self):
        from app.services.lesson_library import generation, search

        owner = self.fixture.owner
        editor = self.fixture.login("operator")
        created = self.fixture.post(owner, "/api/community/lesson-records", {
            "source": "teacher-notes",
            "text": "LESSON\nTitle: Woodland animals\nWORDS\nfox\nhare\notter\ndeer\nbadger\nowl\nEND LESSON",
        })
        self.assertEqual(created.status_code, 201)
        selector = created.json["public_id"]
        submitted = self.post(owner, "/api/community/lesson-records/list", {
            "id": selector, "ages": {"min": 7, "max": 10}, "categories": ["animals"],
            "rights": True, "no_names": True,
        })
        self.assertEqual(submitted.status_code, 200, submitted.get_data(as_text=True))
        submission = submitted.json
        public_id = submission["public_id"]
        approved = self.post(editor, "/api/admin/lesson-reviews/action", {
            "action": "list", "public_id": public_id, "submission_id": submission["submission_id"],
            "version": submission["version"], "read": True,
        })
        self.assertEqual(approved.status_code, 200, approved.get_data(as_text=True))
        index = generation.GenerationStore(Path(self.fixture.tmp.name) / "public-lesson-index")
        page = f"/library/lesson/{public_id}"
        self.assertEqual(self.fixture.anon.get(page).status_code, 200)
        from app.services.lesson_records import check
        with patch.object(check, "_name_fields", side_effect=AssertionError("Name check during preview")):
            preview = self.fixture.post(owner, "/api/community/lesson-records/preview", {"public_id": public_id})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json["lesson"]["title"], "Woodland animals")
        self.assertNotIn(selector, preview.get_data(as_text=True))
        with self.fixture.db() as db:
            self.assertTrue(search.build(db, store=index))
            old_share = db.execute("SELECT public_share_id FROM lesson_library WHERE public_id=?",
                                   (public_id,)).fetchone()[0]

        status = f"/admin/users/{self.fixture.ids['creator']}/status"
        self.assertEqual(self.fixture.post(editor, status, {"status": "suspended"}).status_code, 302)
        self.assertEqual(self.fixture.anon.get(page).status_code, 404)
        self.assertEqual(self.fixture.post(editor, "/api/community/lesson-records/preview",
                                           {"public_id": public_id}).status_code, 404)
        with self.fixture.db() as db:
            self.assertEqual(search.search(db, "woodland animals", store=index)["results"], [])
            self.assertIsNotNone(db.execute("SELECT 1 FROM lesson_revocations WHERE kind='share' AND target_id=?",
                                            (old_share,)).fetchone())

        self.assertEqual(self.fixture.post(editor, status, {"status": "active"}).status_code, 302)
        self.assertEqual(self.fixture.anon.get(page).status_code, 200)
        with self.fixture.db() as db:
            new_share = db.execute("SELECT public_share_id FROM lesson_library WHERE public_id=?",
                                   (public_id,)).fetchone()[0]
            self.assertNotEqual(new_share, old_share)
