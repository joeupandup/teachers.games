"""A press on a game opens it at once (the owner, 28 Dec 2026). Run with the portal's Python and -B.

Made-up teachers and games in a temporary folder, no server and no network. A game that is kept here starts on its own
play page; a game on another website opens at its own reviewed address, and nothing in the request can change where
that leads.
"""
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test

ELSEWHERE = "https://moss-garden.vercel.app/"


class OpenAtOnceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = quarantine_test.QuarantineTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        blocked = patch("socket.socket.connect", side_effect=AssertionError("No network calls in this check"))
        cls.addClassCleanup(blocked.stop)
        blocked.start()

    def publish(self, title, **fields):
        fx = self.fixture
        fx.post(fx.owner, "/dashboard/games/new", {
            "title": title, "summary": "Demo classroom activity", "licence_id": str(fx.licence), "action": "publish",
            "ownership_attested": "1", **fields})
        return self.game(title)

    def linked(self, title, url=ELSEWHERE):
        return self.publish(title, ingest_path="external", external_url=url, runtime_type="external_launch")

    def game(self, title):
        with self.fixture.db() as db:
            return dict(self.fixture.one(db, "SELECT * FROM games WHERE title=?", (title,)))

    def test_game_that_is_kept_here(self):
        game = self.publish("River Delta Quiz", ingest_path="paste",
                            html="<!doctype html><html><head><title>Demo</title></head><body>Demo</body></html>")
        with self.fixture.get(self.fixture.guest, f"/games/{game['slug']}/play?go=1") as page:
            self.assertEqual(page.status_code, 200)
            self.assertIn(b"data-start-hosted", page.data)
            self.assertIn(b"js/game-activity.js", page.data)

    def test_game_on_another_website(self):
        fx = self.fixture
        game = self.linked("Moss Garden")
        self.assertEqual(game["status"], "published")
        path = f"/games/{game['slug']}/play"
        for query in ("?go=1", "?go=1&url=https://elsewhere.example/", "?lang=en&go=1&next=//elsewhere.example"):
            with fx.get(fx.guest, path + query) as page:
                self.assertEqual((page.status_code, page.headers["Location"]), (302, ELSEWHERE), query)
                self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
                self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertEqual(self.game("Moss Garden")["play_count"], game["play_count"] + 1, "one browser counts once a day")
        # Without the press the page says where it leads.
        for query in ("", "?go=0"):
            with fx.get(fx.guest, path + query) as page:
                self.assertEqual(page.status_code, 200)
                self.assertIn(ELSEWHERE.encode(), page.data)

    def test_link_that_nobody_approved(self):
        fx = self.fixture
        game = self.linked("Quiet Harbour", "https://school.example.org/harbour")
        self.assertEqual(game["status"], "pending_review")
        for client in (fx.guest, fx.other, fx.owner):
            with fx.get(client, f"/games/{game['slug']}/play?go=1") as page:
                self.assertEqual(page.status_code, 404)
                self.assertNotIn("Location", page.headers)

    def test_game_in_quarantine(self):
        fx = self.fixture
        game = self.linked("Copper Bell", "https://copper-bell.vercel.app/")
        fx.post(fx.admin, f"/admin/games/{game['id']}/status", {
            "moderation": "quarantine", "serial": game["status_serial"], "version": game["current_version"]})
        with fx.get(fx.guest, f"/games/{game['slug']}/play?go=1") as page:
            self.assertEqual(page.status_code, 404)
            self.assertNotIn("Location", page.headers)


if __name__ == "__main__":
    unittest.main(verbosity=2)
