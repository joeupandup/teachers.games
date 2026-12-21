"""Owner review of a proposed case study, using only the temporary clean-local fixture."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test


OLD_HOST = "learning.example.org"
OLD_URL = f"https://{OLD_HOST}/articles/seedlings"
BLOCKED = (400, 403, 404, 409, 410, 422)
INVALID = (200, 400, 403, 409, 422)


class CaseReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fx = cls.fx = quarantine_test.QuarantineTest()
        cls.addClassCleanup(fx.doCleanups)
        fx.setUp()
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            block = patch(target, side_effect=AssertionError("The proposal must be local"))
            cls.addClassCleanup(block.stop)
            cls.addClassCleanup(block.start().assert_not_called)
        with fx.db() as db:
            cls.licence = fx.one(db, "SELECT id FROM licences WHERE slug='view-only'")["id"]

    def setUp(self):
        fx = self.fx
        self.fields = {
            "title": "School garden " + self._testMethodName[5:].replace("_", " "),
            "summary": "Use a record of plant growth to compare two predictions.",
            "language_focus": "Biology", "activity_format": "case_study",
            "students": "Teams of four", "prep_minutes": "2", "duration_minutes": "8",
            "materials": "A pencil and a sheet of paper for each team.",
            "learning_objective": "Distinguish a single observation from a general conclusion.",
            "steps": "Read both measurements.\nWrite an explanation.\nCompare explanations in pairs.",
            "prompts": "One shoot grew 4 cm. A second grew 6 cm. Is the second variety always faster?",
            "scoring": "No. Two measurements cannot establish a general rule. Award a point for that reason.",
        }
        fx.post(fx.owner, "/dashboard/games/new", {
            "title": self.fields["title"], "creation_type": "question_set", "ingest_path": "external",
            "runtime_type": "external_launch", "external_url": OLD_URL,
            "licence_id": str(self.licence), "ownership_attested": "1", "action": "publish",
        })
        with fx.db() as db:
            self.gid = fx.one(db, "SELECT id FROM games WHERE title=?", (self.fields["title"],))["id"]
            # Model a public listing from before external-link moderation.
            fx.write(db, "UPDATE games SET status='published',published_at=created_at WHERE id=?", (self.gid,))
        self.path = f"/dashboard/activities/{self.gid}/case-study"
        self.item, self.history = self.state()
        self.assertEqual(self.item["owner_id"], fx.ids["creator"])
        self.assertEqual(self.history[0]["external_url"], OLD_URL)
        self.assertEqual(len(self.history), 1)

    def state(self):
        with self.fx.db() as db:
            item = self.fx.one(db, "SELECT * FROM games WHERE id=?", (self.gid,))
            history = self.fx.all(db, "SELECT * FROM game_versions WHERE game_id=? ORDER BY version_number",
                                  (self.gid,))
        return dict(item), [dict(row) for row in history]

    def propose(self):
        from app.services import case_review, paper
        self.assertEqual(set(self.fields), set(paper.KEYS))
        with self.fx.app.test_request_context(self.path, base_url=quarantine_test.ORIGIN), self.fx.db() as db:
            self.assertTrue(case_review.propose(db, self.gid, dict(self.fields), self.fx.ids["site_admin"]))
        self.assertEqual(self.state(), (self.item, self.history))

    def payload(self, **updates):
        return dict(self.fields, **{
            "licence_id": str(self.licence), "ownership_attested": "1", "action": "publish",
            "version": str(self.item["current_version"]), "serial": str(self.item["status_serial"]),
            **updates,
        })

    def reject(self, client=None, expected=BLOCKED, csrf=True, **changes):
        before = self.state()
        self.fx.post(client or self.fx.owner, self.path, self.payload(**changes), expected, csrf=csrf)
        self.assertEqual(self.state(), before)

    def test_owner_confirmation_preserves_history(self):
        fx = self.fx
        self.propose()
        with fx.get(fx.owner, self.path) as preview:
            self.assertEqual(preview.status_code, 200)
            self.assertIn(self.fields["prompts"].encode(), preview.data)
            for name in ("version", "serial", "ownership_attested"):
                self.assertIn(f'name="{name}"'.encode(), preview.data)
        slug = self.item["slug"]
        with fx.get(fx.guest, f"/api/library/game/{slug}") as page:
            self.assertEqual(page.get_json()["external"]["url"], OLD_URL)
            self.assertNotIn(self.fields["prompts"].encode(), page.data)
        self.assertEqual(self.state(), (self.item, self.history))
        fx.post(fx.owner, self.path, self.payload(), (302, 303))
        result, versions = self.state()
        for key in ("id", "slug", "public_id", "owner_id", "licence_id", "published_at"):
            self.assertEqual(result[key], self.item[key], key)
        self.assertEqual(result["status"], "published")
        self.assertEqual(result["creation_type"], "paper")
        self.assertEqual(result["classroom_mode"], "case_study")
        self.assertEqual(result["current_version"], 2)
        self.assertEqual(result["rights_attested_by"], self.item["owner_id"])
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[0], self.history[0])
        current = versions[1]
        self.assertEqual(current["runtime_type"], "hosted")
        self.assertFalse(current["external_url"])
        self.assertEqual(current["created_by"], self.item["owner_id"])
        from app.storage_paths import resolve_under_game_version
        snapshot = resolve_under_game_version(current["html_path"], result["public_id"], 2).read_bytes()
        self.assertNotIn(OLD_HOST.encode(), snapshot)
        for key in ("prompts", "scoring"):
            self.assertIn(self.fields[key].encode(), snapshot)
        for url in (f"/games/{slug}", f"/games/{slug}/play", f"/api/library/game/{slug}",
                    "/api/library/catalogue?type=paper&mode=case_study"):
            with fx.get(fx.guest, url) as page:
                self.assertEqual(page.status_code, 200, url)
                self.assertNotIn(OLD_HOST.encode(), page.data, url)
                if "/catalogue?" in url:
                    self.assertIn(slug, [row["slug"] for row in page.get_json()["games"]])
                elif not url.endswith("/play"):
                    self.assertIn(self.fields["prompts"].encode(), page.data)
                    self.assertIn(self.fields["scoring"].encode(), page.data)
        self.reject(expected=(*BLOCKED, 302, 303))

    def test_proposal_and_owner_required(self):
        fx = self.fx
        self.reject()
        self.propose()
        with fx.get(fx.guest, self.path) as page:
            self.assertIn(page.status_code, (302, 303, 401, 403))
        for actor in (fx.other, fx.moderator, fx.admin):
            with fx.get(actor, self.path) as page:
                self.assertIn(page.status_code, (403, 404))
                self.assertNotIn(self.fields["prompts"].encode(), page.data)
            self.reject(actor)
        self.reject(csrf=False, expected=400)
        self.reject(version="88")
        self.reject(serial=str(self.item["status_serial"] + 1))

    def test_complete_approved_content(self):
        self.propose()
        for change in ({"ownership_attested": ""}, {"prompts": ""}, {"scoring": " "},
                       {"steps": "Follow this page to see all the instructions " + OLD_URL},
                       {"licence_id": str(self.fx.licence)}, {"external_url": OLD_URL}):
            with self.subTest(change=change):
                self.reject(expected=INVALID, **change)

    def test_quarantine(self):
        fx = self.fx
        self.propose()
        fx.post(fx.admin, f"/admin/games/{self.gid}/status", {
            "moderation": "quarantine", "serial": self.item["status_serial"], "version": 1,
        })
        item, _ = self.state()
        self.assertEqual(item["status"], "quarantined")
        with fx.get(fx.owner, self.path) as page:
            self.assertIn(page.status_code, BLOCKED)
        self.reject(serial=str(item["status_serial"]))

    def test_suspended_owner(self):
        fx = self.fx
        self.propose()
        with fx.get(fx.owner, "/api/studio/state") as state:
            token = state.get_json()["csrf"]
        try:
            with fx.db() as db:
                fx.write(db, "UPDATE users SET status='suspended' WHERE id=?", (self.item["owner_id"],))
            self.reject(csrf=False, csrf_token=token, expected=(*BLOCKED, 302, 303, 401))
        finally:
            with fx.db() as db:
                fx.write(db, "UPDATE users SET status='active' WHERE id=?", (self.item["owner_id"],))
            fx.owner = fx.login("creator")

    def test_copyright_hold(self):
        from app.services.security import iso
        self.propose()
        with self.fx.db() as db:
            self.fx.write(db, """INSERT INTO copyright_checks(game_id,version_number,level,findings,
                state,wanted_status,created_at) VALUES (?,1,'held','[]','open','published',?)""",
                          (self.gid, iso()))
        self.reject()

    def test_changed_destination(self):
        self.propose()
        # Simulate an inconsistent synthetic source, even with an unchanged version number.
        with self.fx.db() as db:
            self.fx.write(db, "UPDATE game_versions SET external_url=? WHERE game_id=?",
                          (OLD_URL + "-revised", self.gid))
        self.reject()

    def test_new_source_version(self):
        self.propose()
        self.fx.post(self.fx.owner, f"/dashboard/games/{self.gid}/edit", {
            "action": "replace_code", "ownership_attested": "1", "ingest_path": "external",
            "runtime_type": "external_launch", "external_url": "https://sprouts.vercel.app/",
        })
        item, _ = self.state()
        self.assertGreater(item["current_version"], self.item["current_version"])
        self.reject()
        self.reject(version=str(item["current_version"]), serial=str(item["status_serial"]))


def load_tests(loader, tests, pattern):
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_case_review_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=90)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_case_review_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
