"""Inline synthetic voice cleanup through the registered moderation routes."""
from pathlib import Path
import unittest

from tests import test_lesson_moderation as moderation


class LessonVoiceModerationTests(unittest.TestCase):
    def test_quarantine_and_takedown_purge_packs_and_only_unused_clips(self):
        fixture = moderation.LessonModerationTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        from app.services.lesson_voice import migration, worker

        app = fixture.fixture.app
        app.testing = True
        app.config.update(LESSON_VOICE="stand-in", LESSON_APPROVED_LISTING_LANGUAGES=("en",))
        engine = worker.provider("stand-in", testing=True)
        app.extensions["lesson_voice_stand_in"] = engine
        self.assertFalse(app.config["LESSON_CODE_SHARE"])

        first = fixture._make()
        second = fixture._make(text="""LESSON
Title: Picnic vocabulary
Taught in: English
WORDS
apple
basket
blanket
field
lemonade
sunshine
END LESSON""")

        public_ids = []
        for selector in (first, second):
            submission = fixture._submit(selector)
            self.assertEqual(submission.status_code, 200, submission.get_json())
            public_id = submission.json["public_id"]
            approval = fixture._action(fixture.editor, public_id, "list")
            self.assertEqual(approval.status_code, 200, approval.get_json())
            public_ids.append(public_id)

        lock = Path(fixture.fixture.tmp.name) / "voice-moderation.lock"
        with app.app_context():
            self.assertTrue(worker.prepare_next(engine, lock_path=lock))
            self.assertTrue(worker.prepare_next(engine, lock_path=lock))

        def counts():
            with fixture.fixture.db() as db:
                return [db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in migration.TABLES]

        self.assertEqual(counts(), [2, 11, 2, 12, 2])
        quarantined = fixture._post(fixture.editor, "/api/community/lesson-reports", {
            "public_id": public_ids[0], "reason": "personal", "line": "cards/0",
            "note": "Synthetic personal-details review.",
        })
        self.assertEqual(quarantined.status_code, 200, quarantined.get_json())
        self.assertEqual(fixture.fixture.anon.get(f"/library/lesson/{public_ids[0]}").status_code, 404)
        self.assertEqual(fixture.fixture.anon.get(f"/library/lesson/{public_ids[1]}").status_code, 200)
        self.assertEqual(counts(), [1, 6, 1, 6, 1])

        taken_down = fixture._action(fixture.editor, public_ids[1], "takedown")
        self.assertEqual(taken_down.status_code, 200, taken_down.get_json())
        self.assertEqual(fixture.fixture.anon.get(f"/library/lesson/{public_ids[1]}").status_code, 404)
        self.assertEqual(counts(), [0, 0, 0, 0, 0])
