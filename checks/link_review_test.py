"""Check Teachers.games external submissions with synthetic users on clean-local.

Run this file in a fresh process with the portal's Python and -B. Flask's
test client does not open a server. No provider names are resolved or visited.
"""
from datetime import timedelta
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test


class LinkReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Install once. Each test creates and operates on its own uniquely named games.
        cls.fixture = quarantine_test.QuarantineTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            blocked = patch(target, side_effect=AssertionError("No network calls during link review"))
            cls.addClassCleanup(blocked.stop)
            cls.addClassCleanup(blocked.start().assert_not_called)

    def game(self, game_id):
        with self.fixture.db() as db:
            return dict(self.fixture.one(db, """SELECT g.*, v.external_url, v.runtime_type
                        FROM games g JOIN game_versions v ON v.game_id=g.id AND v.version_number=g.current_version
                        WHERE g.id=?""", (game_id,)))

    def submit(self, title, url, *, runtime="external_launch", action="publish", client=None):
        fx = self.fixture
        fx.post(client or fx.owner, "/dashboard/games/new", {
            "title": title, "ingest_path": "external", "external_url": url, "runtime_type": runtime,
            "creation_type": "quiz", "licence_id": str(fx.licence), "action": action, "ownership_attested": "1",
        })
        with fx.db() as db:
            game_id = fx.one(db, "SELECT id FROM games WHERE title=?", (title,))["id"]
        return self.game(game_id)

    def check_hidden(self, game):
        fx = self.fixture
        for client in (fx.guest, fx.other):
            for route in ("/api/library/catalogue", "/api/library/creators/creator", "/api/studio/catalogue"):
                with fx.get(client, route) as response:
                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn(game["slug"].encode(), response.get_data())
                    self.assertNotIn(game["external_url"].encode(), response.get_data())
                    self.assertIn(fx.control["slug"].encode(), response.get_data())
            for route in ("/games/{}", "/games/{}/play", "/api/library/game/{}", "/api/studio/game/{}"):
                with fx.get(client, route.format(game["slug"])) as response:
                    self.assertEqual(response.status_code, 404, route)
                    self.assertNotIn(game["external_url"].encode(), response.get_data())

    def decision(self, game, *, action="approve_link", client=None, expected=302, csrf=True, **updates):
        fx = self.fixture
        args = {"moderation": action, "serial": game["status_serial"], "version": game["current_version"]}
        fx.post(client or fx.admin, f"/admin/games/{game['id']}/status", {**args, **updates}, expected, csrf=csrf)
        return self.game(game["id"])

    def edit(self, game, action, **fields):
        fx = self.fixture
        fx.post(fx.owner, f"/dashboard/games/{game['id']}/edit",
                {"title": game["title"], "action": action, "ownership_attested": "1", **fields})
        return self.game(game["id"])

    def check_queue(self, game, *, listed):
        fx = self.fixture
        with fx.get(fx.admin, "/admin/games?status=links") as response:
            self.assertEqual(response.status_code, 200)
            body = response.get_data()
            self.assertEqual(game["title"].encode() in body, listed)
            self.assertNotIn(fx.control["title"].encode(), body)
            if listed:
                self.assertIn(b'approve_link', body)

    def check_public(self, game):
        fx = self.fixture
        self.assertEqual(game["status"], "published", game["title"])
        with fx.get(fx.guest, f"/api/library/game/{game['slug']}") as response:
            self.assertEqual(response.status_code, 200, game["title"])
            self.assertIn(game["external_url"].encode(), response.get_data())

    def test_supported_lesson_links(self):
        fx = self.fixture
        # Use two different teachers for the auto-eligible and review examples.
        for name, url in (
            ("Orbit Prism", "https://classroom.vercel.app/"),
            ("Planet Parade", "https://classroom.lovable.app/"),
            ("Flower Garden", "https://classroom.base44.app/"),
            ("Arrow Shapes", "https://claude.ai/public/artifacts/12bdfdef-1234-4222-8888-ccccddeeffff"),
            ("Magnetic Trails", "https://magnetic-trails.chatgpt.site/"),
            ("Number Stars", "https://chatgpt.com/canvas/shared/0123456789abcdef0123456789abcdef"),
            ("Lake Reflections", "https://gemini.google.com/share/0123456789ab"),
            ("Moon Shadow", "https://share.gemini.google/AbCd1234EfGh"),
        ):
            with self.subTest(eligible=name):
                game = self.submit(name, url, client=fx.other)
                self.check_public(game)
                self.check_queue(game, listed=False)

    def test_preexisting_public_article(self):
        fx = self.fixture
        item = self.submit("Ledger Class", "https://school.example.org/articles/ledger", client=fx.other)
        self.assertEqual(item["status"], "pending_review")
        # Simulate a listing published before the review queue was introduced.
        with fx.db() as db:
            fx.write(db, "UPDATE games SET status='published', published_at=created_at WHERE id=?", (item["id"],))
        legacy = self.game(item["id"])
        self.check_public(legacy)
        with fx.get(fx.admin, "/admin/games?status=links&q=school.example.org") as page:
            self.assertEqual(page.status_code, 200)
            self.assertIn(b'Already public', page.data)
            self.assertIn(b'Ledger Class', page.data)
            self.assertIn(legacy["external_url"].encode(), page.data)
            self.assertNotIn(b'href="' + legacy["external_url"].encode(), page.data)
        self.check_public(self.game(item["id"]))
        isolated = self.decision(legacy, action="quarantine")
        self.assertEqual(isolated["status"], "quarantined")
        self.check_hidden(isolated)
        self.check_queue(isolated, listed=False)

    def test_malformed_link(self):
        fx = self.fixture
        invalid = "Malformed Link"
        fx.post(fx.owner, "/dashboard/games/new", {
            "title": invalid, "ingest_path": "external", "external_url": "http://games.example.org/quiz",
            "runtime_type": "external_launch", "licence_id": str(fx.licence), "action": "publish",
            "ownership_attested": "1",
        }, (200, 400, 422))
        with fx.db() as db:
            self.assertIsNone(fx.one(db, "SELECT id FROM games WHERE title=?", (invalid,)))

    def pending(self, title, url, **kwargs):
        game = self.submit(title, url, **kwargs)
        self.assertEqual(game["status"], "pending_review", url)
        self.check_hidden(game)
        self.check_queue(game, listed=True)
        return game

    def test_admin_decision_and_replacement(self):
        fx = self.fixture
        first = self.pending("Blue Heron Review", "https://games.example.org/quiz")
        for viewer in (fx.owner, fx.admin):
            with fx.get(viewer, f"/api/studio/game/{first['slug']}") as page:
                self.assertEqual(page.status_code, 200)
                self.assertTrue(page.get_json()["link_pending"])
                self.assertFalse(page.get_json()["external"]["url"])
            with fx.get(viewer, f"/games/{first['slug']}/play") as page:
                self.assertIn(page.status_code, (200, 403, 404))
                self.assertNotIn(first["external_url"].encode(), page.get_data())

        # Only a deliberate decision by an administrator on this same upload may release it.
        for actor in (fx.moderator, fx.other, fx.owner):
            self.assertEqual(self.decision(first, client=actor, expected=403)["status"], "pending_review")
        self.assertEqual(self.decision(first, csrf=False, expected=400)["status"], "pending_review")
        for mismatch in ({"version": 2}, {"serial": first["status_serial"] + 1}):
            stale = self.decision(first, expected=(302, 409), **mismatch)
            self.assertEqual(stale["status"], "pending_review")
        fx.post(fx.admin, f"/admin/games/{first['id']}/status",
                {"status": "published", "serial": first["status_serial"], "version": first["current_version"]},
                (302, 400, 403, 409))
        self.assertEqual(self.game(first["id"])["status"], "pending_review")
        approved = self.decision(first)
        self.check_public(approved)
        self.check_queue(approved, listed=False)

        # Approval is for the reviewed version. A new URL on the same host must wait again.
        changed = self.edit(approved, "replace_code", ingest_path="external", runtime_type="external_launch",
                            external_url="https://games.example.org/edited-quiz")
        self.assertEqual(changed["current_version"], approved["current_version"] + 1)
        self.assertEqual(changed["status"], "pending_review")
        self.check_queue(changed, listed=True)
        self.check_hidden(changed)
        self.assertEqual(self.decision(first, expected=(302, 409))["status"], "pending_review")
        # Even re-entering the original address creates a new version that was never reviewed.
        repeated = self.edit(changed, "replace_code", ingest_path="external", runtime_type="external_launch",
                             external_url=approved["external_url"])
        self.assertGreater(repeated["current_version"], changed["current_version"])
        self.assertEqual(self.edit(repeated, "publish")["status"], "pending_review")
        self.check_queue(repeated, listed=True)
        self.check_hidden(repeated)

    def test_lookalike_host_and_quarantine(self):
        isolated = self.pending("Blue Pool Review", "https://classroom.vercel.app.example.org/",
                                runtime="external_embed")
        locked = self.decision(isolated, action="quarantine")
        self.assertEqual(locked["status"], "quarantined")
        self.check_queue(locked, listed=False)
        self.assertEqual(self.decision(locked, expected=(302, 400, 409))["status"], "quarantined")
        self.check_hidden(locked)
        released = self.decision(locked, action="release")
        self.assertEqual(released["status"], "unpublished")
        self.assertEqual(self.edit(released, "publish")["status"], "pending_review")

    def test_provider_home_and_copyright_hold(self):
        fx = self.fixture
        held = self.pending("Blue Lake Review", "https://claude.ai/")
        from app.services.security import iso
        with fx.db() as db:
            fx.write(db, """INSERT INTO copyright_checks (game_id, version_number, level, findings,
                            state, wanted_status, created_at) VALUES (?, ?, 'held', '[]', 'open', 'published', ?)""",
                     (held["id"], held["current_version"], iso()))
        blocked = self.decision(held, expected=(302, 409))
        self.assertEqual(blocked["status"], "pending_review")
        self.check_hidden(blocked)
        with fx.db() as db:
            self.assertIsNotNone(fx.one(db, "SELECT id FROM copyright_checks WHERE game_id=? AND state='open'",
                                        (held["id"],)))

    def test_draft_published_later(self):
        draft = self.submit("Dawn Meadow", "https://games.example.org/draft", action="draft")
        self.assertEqual(draft["status"], "draft")
        self.check_queue(draft, listed=False)
        submitted = self.edit(draft, "publish")
        self.assertEqual(submitted["status"], "pending_review")
        self.check_queue(submitted, listed=True)
        self.check_hidden(submitted)

    def test_ten_submissions_per_teacher_per_window(self):
        from app.services import rate_limit
        fx = self.fixture
        # Align the test with an unused fixed window, independent of the wall clock and other tests.
        start = (rate_limit.utcnow() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        with patch.object(rate_limit, "utcnow", return_value=start) as clock:
            for number in range(10):
                draft = self.submit(f"Meadow draft {number}", f"https://games.example.org/sample-{number}",
                                    action="draft")
                self.assertEqual(draft["status"], "draft")
            clock.return_value = start + timedelta(seconds=599)
            fx.post(fx.owner, "/dashboard/games/new", {
                "title": "Meadow overflow", "ingest_path": "external", "action": "draft",
                "external_url": "https://games.example.org/overflow", "runtime_type": "external_launch",
                "licence_id": str(fx.licence),
            }, 429)
            with fx.db() as db:
                self.assertIsNone(fx.one(db, "SELECT id FROM games WHERE title='Meadow overflow'"))
            other = self.submit("Neighbouring desk", "https://games.example.org/other",
                                client=fx.other, action="draft")
            self.assertEqual(other["owner_id"], fx.ids["reader_z"])
            clock.return_value = start + timedelta(seconds=600)
            fresh = self.submit("Next window", "https://games.example.org/fresh", action="draft")
            self.assertEqual(fresh["status"], "draft")

    def test_screenshot_queue_retry_and_final_render_check(self):
        from app import config
        from app.services import automatic_screenshots as shots, screenshot_renderer as renderer
        fx = self.fixture
        waiting = self.pending("Golden Crown Review", "https://games.example.org/trees")
        screenshot = f"/dashboard/games/{waiting['id']}/screenshot"
        with patch.object(config, "AUTO_SCREENSHOTS_ENABLED", True), \
                patch.object(renderer, "run_browser", return_value=b"mock screenshot") as browser:
            with fx.db() as db:
                queue = {row["id"] for row in shots._queue_games(db)}
                version = dict(fx.one(db, "SELECT * FROM game_versions WHERE game_id=? AND version_number=?",
                                      (waiting["id"], waiting["current_version"])))
            self.assertIn(fx.control["id"], queue)
            self.assertNotIn(waiting["id"], queue)
            with fx.get(fx.owner, screenshot) as status:
                self.assertEqual(status.get_json()["state"], "paused")
            fx.post(fx.owner, screenshot, {}, 409)
            self.assertFalse(shots.retry(waiting))
            with self.assertRaises(renderer.ScreenshotRenderFailed):
                renderer.render(waiting, version)
            browser.assert_not_called()

            # Positive control with a mock browser, then re-check the same stale job after quarantine.
            approved = self.decision(waiting)
            with fx.db() as db:
                self.assertIn(approved["id"], {row["id"] for row in shots._queue_games(db)})
            with patch.object(config, "AUTO_SCREENSHOT_PLAY", True), patch.object(renderer, "backend", return_value="local"):
                picture = renderer.render(approved, version)
                self.assertIsInstance(picture, renderer.GameplayCapture)
                self.assertEqual(picture, b"mock screenshot")
            browser.assert_called_once_with({"url": waiting["external_url"], "allow_remote": True,
                                            "linked": True, "play": True, "verify_gameplay": True, "menu_ok": False})
            self.assertEqual(self.decision(approved, action="quarantine")["status"], "quarantined")
            browser.reset_mock()
            with self.assertRaises(renderer.ScreenshotRenderFailed):
                renderer.render(approved, version)
            browser.assert_not_called()

    def test_redirect_and_rollback(self):
        redirect = self.pending("Blue Hills Review", "https://classroom.vercel.app/?redirect=https%3A%2F%2Fexample.org%2F")
        # Roll back from a hosted version to a never approved external one.
        hosted = self.edit(redirect, "replace_code", ingest_path="paste",
                           html="<!doctype html><html><head><title>Map</title></head><body>Trees</body></html>")
        self.assertEqual(hosted["runtime_type"], "hosted")
        if hosted["status"] != "published":
            hosted = self.edit(hosted, "publish")
        self.assertEqual(hosted["status"], "published")
        reverted = self.edit(hosted, "rollback", version_number=str(redirect["current_version"]))
        self.assertEqual(reverted["external_url"], redirect["external_url"])
        self.assertEqual(reverted["status"], "pending_review")
        self.check_hidden(reverted)
        self.check_queue(reverted, listed=True)


def load_tests(loader, tests, pattern):
    # The clean installer requires each app in its own process. During directory
    # discovery leave the parent free for the separate quarantine fixture.
    if not pattern or __name__ == "__main__":
        return tests

    def isolated_link_suite():
        subprocess.run([sys.executable, "-B", __file__], check=True, timeout=90)

    return unittest.TestSuite([unittest.FunctionTestCase(isolated_link_suite)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
