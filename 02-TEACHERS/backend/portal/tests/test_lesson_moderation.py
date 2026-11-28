"""Library release gates, board eligibility and report lifecycles."""
import json
import unittest

from tests import test_security_remediation as fixtures
from tests.lesson_route_matrix import BOARD_ORIGIN

LESSON_TEXT = """LESSON
Title: Fruit and seeds
Taught in: English
WORDS
apple
pear
orange
peach
watermelon
banana
END LESSON"""


class LessonModerationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        from app.services.lesson_seals import PureSigningKey

        self.owner = self.fixture.owner
        self.editor = self.fixture.login("operator")
        self.fixture.app.config.update(LESSON_LISTING="review", LESSON_APPROVED_LISTING_LANGUAGES=(),
                                       LESSON_BOARD_LIVE=True, LESSON_BOARD_ORIGINS=(BOARD_ORIGIN,),
                                       LESSON_BOARD_SEARCH_LIVE=False, LESSON_CODE_SHARE=False,
                                       LESSON_SIGNER=("fixture", PureSigningKey(bytes(range(32)))))

    def _post(self, client, route, payload):
        return client.post(route, json=payload, headers={"X-CSRF-Token": self.fixture.csrf(client)})

    def _board_lookup(self, **selector):
        return self.fixture.anon.post(
            "/api/public/v1/lesson-codes/lookup", data=json.dumps({**selector, "token": None}),
            content_type="text/plain;charset=UTF-8", headers={"Origin": BOARD_ORIGIN},
        )

    def _make(self, source="teacher-notes", text=LESSON_TEXT):
        response = self.fixture.post(self.owner, "/api/community/lesson-records",
                                     {"source": source, "text": text})
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.json["public_id"]

    def _submit(self, selector):
        with self.fixture.db() as db:
            category = db.execute(
                "SELECT code FROM taxonomy_values WHERE facet='topic' AND status='live' ORDER BY id LIMIT 1"
            ).fetchone()["code"]
        return self._post(self.owner, "/api/community/lesson-records/list", {
            "id": selector, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
            "categories": [category], "credit": False,
        })

    def _action(self, who, public_id, action, *, submission=None, read=True):
        data = {
            "public_id": public_id, "action": action, "reason": "Synthetic editorial review",
        }
        if action in ("list", "fix"):
            if submission is None:
                with self.fixture.db() as db:
                    submission = db.execute("""SELECT s.id AS submission_id,s.version_number AS version
                        FROM lesson_submissions s JOIN lesson_library l ON l.lesson_id=s.lesson_id
                        WHERE l.public_id=? AND s.state='pending'""", (public_id,)).fetchone()
            if submission:
                data.update(submission_id=submission["submission_id"], version=submission["version"], read=read)
        return self._post(who, "/api/admin/lesson-reviews/action", data)

    def test_listing_requires_source_editor_and_language_clearance(self):
        self.assertEqual(self._submit(self._make(source="book-rewritten")).status_code, 403)
        queued = self._submit(self._make())
        self.assertEqual(queued.status_code, 200, queued.get_data(as_text=True))
        public_id = queued.json["public_id"]
        public_page = f"/library/lesson/{public_id}"
        self.assertEqual(self.fixture.anon.get(public_page).status_code, 404)
        self.assertEqual(self._action(self.owner, public_id, "list").status_code, 403)
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 403)
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        approved = self._action(self.editor, public_id, "list")
        self.assertEqual(approved.status_code, 200, approved.get_data(as_text=True))
        page = self.fixture.anon.get(public_page)
        self.assertEqual(page.status_code, 200, page.get_data(as_text=True)[:2000])
        self.assertIn(b"Fruit and seeds", page.data)
        self.assertIn(b"watermelon", page.data)
        self.assertNotIn(b"creator@example.invalid", page.data)
        profile = self.fixture.anon.get("/api/library/creators/creator")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json["lessons"], [], "a listed lesson with credit off cannot be linked to its owner")


    def test_submission_checks_reject_with_no_queue_write_and_preview_is_owner_only(self):
        valid = self._make()
        preview_url = "/api/community/lesson-records/list-preview"
        previewed = self._post(self.owner, preview_url, {"id": valid})
        self.assertEqual(previewed.status_code, 200, previewed.get_data(as_text=True))
        self.assertIn("watermelon", previewed.json["text"])
        self.assertNotIn(valid, previewed.json["text"])
        self.assertEqual(self._post(self.editor, preview_url, {"id": valid}).status_code, 404)
        self.assertEqual(self._post(self.fixture.anon, preview_url, {"id": valid}).status_code, 401)

        short = LESSON_TEXT.replace("pear\norange\npeach\nwatermelon\nbanana\n", "")
        generic = LESSON_TEXT.replace("Fruit and seeds", "Unit 3")
        teacher_red = LESSON_TEXT.replace("banana", "Contact 0912 345 678")
        for bad_text, expected in ((short, 400), (generic, 400), (teacher_red, 403)):
            with self.subTest(expected=expected):
                self.assertEqual(self._submit(self._make(text=bad_text)).status_code, expected)
        with self.fixture.db() as db:
            categories = [row["code"] for row in db.execute("""SELECT code FROM taxonomy_values
                WHERE facet='topic' AND status='live' ORDER BY id LIMIT 4""").fetchall()]
        for changes in ({"categories": categories}, {"ages": {"min": 9, "max": 7}}, {"rights": False},
                        {"no_names": False}):
            fields = {"id": valid, "rights": True, "no_names": True, "ages": {"min": 7, "max": 9},
                      "categories": categories[:1], "credit": False, **changes}
            self.assertEqual(self._post(self.owner, "/api/community/lesson-records/list", fields).status_code, 400)
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_submissions").fetchone()[0], 0)

    def test_immutable_submission_and_retained_approved_projection(self):
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        selector = self._make()
        first = self._submit(selector).json
        self.assertEqual(self._submit(selector).json, first, "an identical retry consumes no extra intake")
        self.assertEqual(self._action(self.editor, first["public_id"], "list", read=False).status_code, 400)
        self.assertEqual(self._action(self.editor, first["public_id"], "list").status_code, 200)
        public_url = f"/library/lesson/{first['public_id']}"
        edit = self.fixture.post(self.owner, "/api/community/lesson-records/save", {
            "id": selector, "revision": "1", "source": "teacher-notes",
            "text": LESSON_TEXT.replace("Fruit and seeds", "Fruit and leaves"),
        })
        self.assertEqual(edit.status_code, 200, edit.get_data(as_text=True))
        second = self._submit(selector).json
        self.assertEqual(second["public_id"], first["public_id"])
        self.assertEqual(second["version"], 2)
        self.assertNotEqual(second["submission_id"], first["submission_id"])
        self.assertIn(b"Fruit and seeds", self.fixture.anon.get(public_url).data)
        queue = self.editor.get("/admin/lesson-reviews")
        self.assertIn(b"Fruit and leaves", queue.data)
        self.assertIn(b"Complete lesson text", queue.data)
        edit_again = self.fixture.post(self.owner, "/api/community/lesson-records/save", {
            "id": selector, "revision": "2", "source": "teacher-notes",
            "text": LESSON_TEXT.replace("Fruit and seeds", "Fruit and plants"),
        })
        self.assertEqual(edit_again.status_code, 200, edit_again.get_data(as_text=True))
        self.assertEqual(self._action(self.editor, first["public_id"], "list", submission=second).status_code, 409)
        self.assertIn(b"Fruit and seeds", self.fixture.anon.get(public_url).data)
        self.assertEqual(self._action(self.editor, first["public_id"], "fix", submission=second).status_code, 200)
        account = self.owner.get("/dashboard/lesson-listing")
        self.assertIn(b"Synthetic editorial review", account.data)
        self.assertIn(b"Version 1 is still listed.", account.data)

    def test_open_is_separate_from_review_and_off(self):
        selector = self._make()
        app = self.fixture.app
        app.config["LESSON_LISTING"] = "off"
        self.assertEqual(self._submit(selector).status_code, 403)
        app.config["LESSON_LISTING"] = "open"
        self.assertEqual(self._submit(selector).status_code, 403)
        app.config["LESSON_OPEN_LISTING_APPROVED"] = True
        self.assertEqual(self._submit(selector).status_code, 403)
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_submissions").fetchone()[0], 0)
        app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        accepted = self._submit(selector)
        self.assertEqual(accepted.status_code, 200, accepted.get_data(as_text=True))
        self.assertEqual(accepted.json["review"], "none")
        with self.fixture.db() as db:
            listing = db.execute("SELECT review,board_ok FROM lesson_library WHERE public_id=?",
                                 (accepted.json["public_id"],)).fetchone()
            self.assertEqual(tuple(listing), ("none", 0))
            history = db.execute("SELECT reviewed_by,reviewed_at FROM lesson_submissions").fetchone()
            self.assertEqual(tuple(history), (None, None))

    def test_cleared_report_restores_exact_version_and_shields_against_other_reports(self):
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        submitted = self._submit(self._make()).json
        public_id = submitted["public_id"]
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 200)
        reporter = self.fixture.login("moderator")
        with self.fixture.db() as db:
            db.execute("INSERT INTO lesson_contributors(user_id,trust) VALUES(?,'trusted')",
                       (self.fixture.ids["moderator"],))
        raised = self._post(reporter, "/api/community/lesson-reports", {
            "public_id": public_id, "reason": "personal", "line": "cards/0", "note": "Synthetic false report",
        })
        self.assertEqual(raised.status_code, 200)
        public_url = "/library/lesson/" + public_id
        self.assertEqual(self.fixture.anon.get(public_url).status_code, 404)
        with self.fixture.db() as db:
            row = db.execute("SELECT id FROM lesson_reports").fetchone()
        decided = self._post(self.editor, "/api/admin/lesson-reviews/report", {
            "request_id": row["id"], "action": "clear", "reason": "The line contains no personal details.",
        })
        self.assertEqual(decided.status_code, 200, decided.get_data(as_text=True))
        self.assertEqual(self.fixture.anon.get(public_url).status_code, 200)
        another = self._post(reporter, "/api/community/lesson-reports", {
            "public_id": public_id, "reason": "personal", "line": "cards/1", "note": "Second synthetic report",
        })
        self.assertEqual(another.status_code, 200)
        self.assertEqual(self.fixture.anon.get(public_url).status_code, 200)
        with self.fixture.db() as db:
            receipts = db.execute("SELECT caused_hold FROM lesson_reports ORDER BY id").fetchall()
            self.assertEqual([receipt["caused_hold"] for receipt in receipts], [1, 0])

    def test_saved_and_collections_recheck_public_access_and_classes_are_owner_scoped(self):
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        submitted = self._submit(self._make()).json
        public_id = submitted["public_id"]
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 200)
        teacher = self.fixture.login("moderator")
        group = self._post(teacher, "/api/community/lesson-library/collection", {"title": "Fruit practice"})
        self.assertEqual(group.status_code, 201)
        fields = {"public_id": public_id, "collection_id": group.json["id"]}
        self.assertEqual(self._post(self.owner, "/api/community/lesson-library/collect", fields).status_code, 404)
        self.assertEqual(self._post(teacher, "/api/community/lesson-library/collect", fields).status_code, 200)
        self.assertEqual(self._post(teacher, "/api/community/lesson-library/save", {"public_id": public_id}).status_code, 200)
        class_fields = {"title": "Morning group", "grade": "G3", "book": "LG", "unit": "3", "pace": "Review"}
        saved_class = self._post(teacher, "/api/community/lesson-classes/save", class_fields)
        self.assertEqual(saved_class.status_code, 200)
        edits = {**class_fields, "id": saved_class.json["id"], "title": "Different group"}
        self.assertEqual(self._post(self.owner, "/api/community/lesson-classes/save", edits).status_code, 404)
        organizer = teacher.get("/dashboard/lesson-organize?lang=en").get_data(as_text=True)
        self.assertIn("Morning group", organizer)
        self.assertIn("Fruit practice", organizer)
        self.assertIn(f'/library/lesson/{public_id}', organizer)
        self.assertEqual(self._post(self.owner, "/api/community/lesson-records/unlist", {
            "public_id": public_id,
        }).status_code, 200)
        organizer = teacher.get("/dashboard/lesson-organize?lang=en").get_data(as_text=True)
        self.assertNotIn(f'/library/lesson/{public_id}', organizer)
        self.assertIn("Unavailable", organizer)

    def test_board_counts_do_not_establish_teacher_history(self):
        from app.services.lesson_library import activity

        selector = self._make()
        pending = self._submit(selector)
        self.assertEqual(pending.status_code, 200)
        public_id = pending.json["public_id"]
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 200)
        with self.fixture.app.app_context(), self.fixture.db() as db:
            listing = activity.public_listing(db, public_id)
            for index in range(5):
                self.assertTrue(activity.record_use(db, listing, token=f"synthetic-board-{index}"))
            self.assertFalse(activity.has_board_history(db, listing))
            self.assertFalse(activity.record_use(db, listing, user={"id": listing["owner_id"]}))

    def test_takedown_revokes_code_and_keeps_the_editable_lesson(self):
        from app.services import lesson_board, lesson_sharing
        from app.services.lesson_library import publication

        selector = self._make()
        self.fixture.app.config["LESSON_CODE_SHARE"] = True
        configured = self._post(self.owner, "/api/community/lesson-records/share", {
            "id": selector, "written": True, "no_names": True,
        })
        self.assertEqual(configured.status_code, 200, configured.get_data(as_text=True))
        code = configured.json["code"]
        normal_code = lesson_board.normalize_code(code, 9, "chip:")
        self.assertEqual(self._board_lookup(code=code).status_code, 200)
        public_id = self._submit(selector).json["public_id"]
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 200)
        with self.fixture.app.app_context(), self.fixture.db() as db:
            self.assertEqual(len(publication.lesson_shelves(db)[1]), 1)
        reported = self._post(self.fixture.anon, "/api/community/lesson-reports", {
            "public_id": public_id, "reason": "personal", "line": "cards/0", "note": "A synthetic request",
        })
        self.assertEqual(reported.status_code, 200)
        self.assertEqual(self.fixture.anon.get(f"/library/lesson/{public_id}").status_code, 200)
        self.assertEqual(self._action(self.editor, public_id, "takedown").status_code, 200)
        self.assertEqual(self.fixture.anon.get(f"/library/lesson/{public_id}").status_code, 404)
        self.assertEqual(self.fixture.post(self.owner, "/api/community/lesson-records/open",
                                          {"id": selector}).status_code, 200)
        self.assertEqual(self._board_lookup(code=code).status_code, 404)
        with self.fixture.db() as db:
            data = lesson_sharing.revocations(db)
            self.assertEqual(data["format"], "cbg-lessons-revoked/2")
            self.assertTrue({"key", "share", "code"} <= {entry["kind"] for entry in data["entries"]})
            self.assertIn(("code", normal_code), {(entry["kind"], entry["id"]) for entry in data["entries"]})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_shelf_seals").fetchone()[0], 0)

    def test_shelf_manifest_uses_digest_paths_and_reuses_its_recent_seal(self):
        from app.services import lesson_sharing
        from app.services.lesson_library import publication
        from hashlib import sha256

        selector = self._make()
        public_id = self._submit(selector).json["public_id"]
        self.fixture.app.config["LESSON_APPROVED_LISTING_LANGUAGES"] = ("en",)
        self.assertEqual(self._action(self.editor, public_id, "list").status_code, 200)
        with self.fixture.app.app_context(), self.fixture.db() as db:
            manifest, files = publication.lesson_shelves(db)
            listing = db.execute("SELECT * FROM lesson_library WHERE public_id=?", (public_id,)).fetchone()
            share = listing["public_share_id"]
            self.assertIsNone(lesson_sharing.active_code(db, listing["lesson_id"]))
            self.assertEqual(manifest["format"], "cbg-lesson-shelves/3")
            self.assertEqual(manifest["shelves"][0]["entries"], [{"ready": "starter.standard.questions"}])
            entry = manifest["shelves"][1]["entries"][0]
            self.assertEqual(set(entry), {"key", "title", "taught_in", "asks", "lesson"})
            self.assertEqual(entry["key"], listing["lesson_key"])
            self.assertEqual(len(files), 1)
            path, raw = next(iter(files.items()))
            self.assertEqual(path, f"/catalogue/v4/lessons/{sha256(raw).hexdigest()}.json")
            record = json.loads(raw)
            self.assertTrue(record["seal"]["sig"])
            self.assertNotIn("meta", record)
            self.assertNotIn(selector.encode(), raw)
            staff = {"format": "cbg-playlist/1", "lesson": {"key": entry["key"]}, "length": "normal", "party": False}
            unknown = {**staff, "lesson": {"key": "lc" + "0" * 19}}
            next_manifest, next_files = publication.lesson_shelves(db, suggestions=[staff, unknown])
            self.assertEqual(next_manifest["playlists"], [staff])
            self.assertEqual(next_files, files)
        self.assertEqual(self._board_lookup(share=share).status_code, 404)
        self.fixture.app.config["LESSON_BOARD_SEARCH_LIVE"] = True
        opened = self._board_lookup(share=share)
        self.assertEqual(opened.status_code, 200, opened.get_data(as_text=True))
        self.assertEqual(opened.json["share"]["id"], share)
        self.assertNotIn("Set-Cookie", opened.headers)
        self.assertNotIn(selector.encode(), opened.data)
        self.assertFalse(self.fixture.app.config["LESSON_CODE_SHARE"])
