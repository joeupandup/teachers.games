"""A game on hold is nowhere on the website (the owner, 28 Dec 2026). Run with the portal's Python and -B.

Made-up teachers and games in a temporary folder, no server and no network. Each hold is set up the way it arises,
then every public address is opened as a visitor and as another teacher.
"""
import json
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import quarantine_test
else:
    import quarantine_test


class OnHoldTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = quarantine_test.QuarantineTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        blocked = patch("socket.socket.connect", side_effect=AssertionError("No network calls in this check"))
        cls.addClassCleanup(blocked.stop)
        blocked.start()

    def game(self, title):
        with self.fixture.db() as db:
            return dict(self.fixture.one(db, "SELECT * FROM games WHERE title=?", (title,)))

    def publish(self, title, client=None, **fields):
        fx = self.fixture
        form = {"title": title, "summary": "Demo classroom activity", "ingest_path": "paste",
                "html": f"<!doctype html><html><head><title>Demo</title></head><body>{title}</body></html>",
                "licence_id": str(fx.licence), "action": "publish", "ownership_attested": "1", **fields}
        fx.post(client or fx.owner, "/dashboard/games/new", form)
        return self.game(title)

    def seen_by(self, client, game):
        """Every public address that shows this game to this visitor."""
        fx = self.fixture
        with patch.object(quarantine_test, "TITLE", game["title"]), patch.multiple(
                fx, game=game, slug=game["slug"], gid=game["id"]):
            return fx.walk(client)

    def assert_hidden(self, game):
        fx = self.fixture
        for client in (fx.guest, fx.other):
            self.assertEqual(self.seen_by(client, game), set(), game["title"])
            for path in ("/games/{}", "/games/{}/play", "/play-frame/{}", "/api/library/game/{}", "/api/studio/game/{}",
                         "/games/{}/source", "/download/{}.html"):
                with fx.get(client, path.format(game["slug"])) as page:
                    self.assertIn(page.status_code, (401, 404), path)
        # Its own teacher and staff still find it.
        for client in (fx.owner, fx.admin):
            with fx.get(client, f"/api/studio/game/{game['slug']}") as page:
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.get_json()["status"], "pending_review")

    def assert_public(self, game):
        self.assertEqual(self.game(game["title"])["status"], "published")
        self.assertIn(f"/games/{game['slug']}", self.seen_by(self.fixture.guest, self.game(game["title"])))

    def notice(self, game):
        with self.fixture.get(self.fixture.owner, f"/api/studio/game/{game['slug']}?edit=1") as page:
            return page.get_json()["copyright"]

    def let_through(self, game):
        fx = self.fixture
        with fx.db() as db:
            check = fx.one(db, "SELECT id FROM copyright_checks WHERE game_id=? AND state='open'", (game["id"],))
        fx.post(fx.admin, f"/admin/copyright/{game['id']}/through", {"check": str(check["id"])})

    def restart(self):
        """What the website does when it starts."""
        from app.services import on_hold
        with self.fixture.db() as db:
            return on_hold.settle(db)

    def flag(self, game, *, wanted="", findings=None):
        """A possible copyright sign from before this rule: the game stayed public."""
        from app.services.security import iso
        findings = findings or [{"sign": "famous_name", "strength": "maybe", "file": "", "detail": "Somebody"}]
        fx = self.fixture
        with fx.db() as db:
            fx.write(db, """INSERT INTO copyright_checks (game_id,version_number,level,findings,state,wanted_status,created_at)
                            VALUES (?,?,'quiet',?,'open',?,?)""",
                     (game["id"], game["current_version"], json.dumps(findings), wanted, iso()))

    def test_new_game_with_a_possible_sign(self):
        game = self.publish("Pokemon Spelling Race")
        self.assertEqual(game["status"], "pending_review")
        self.assert_hidden(game)
        self.assertEqual(self.notice(game)["state"], "waiting")
        with self.fixture.get(self.fixture.admin, "/admin/copyright") as page:
            self.assertIn(b"Pokemon Spelling Race", page.data)
            self.assertIn(b"Nobody else can see them until you decide.", page.data)
        self.let_through(game)
        self.assert_public(game)

    def test_replaced_version(self):
        """A clean version takes the place of a flagged one: the game comes back by itself."""
        fx = self.fixture
        game = self.publish("River Delta Quiz")
        self.assert_public(game)
        edit = lambda body: fx.post(fx.owner, f"/dashboard/games/{game['id']}/edit", {
            "action": "replace_code", "ingest_path": "paste", "ownership_attested": "1",
            "html": f"<!doctype html><html><head><title>Demo</title></head><body>{body}</body></html>"})
        edit("Catch Pikachu")
        self.assertEqual(self.game("River Delta Quiz")["status"], "pending_review")
        self.assert_hidden(self.game("River Delta Quiz"))
        edit("Catch the heron")
        self.assert_public(game)

    def test_game_flagged_before_this_rule(self):
        game = self.publish("Lantern Parade Quiz")
        self.flag(game)
        self.assert_public(game)
        self.assertEqual(self.restart(), [game["id"]])
        self.assert_hidden(self.game("Lantern Parade Quiz"))
        self.assertEqual(self.restart(), [])
        fx = self.fixture
        with fx.db() as db:
            event = fx.one(db, "SELECT * FROM audit_events WHERE action='game.hold' AND entity_id=?", (str(game["id"]),))
        self.assertEqual(json.loads(event["meta_json"]), {"previous": "published", "reasons": ["copyright_check"]})
        self.let_through(game)
        self.assert_public(game)

    def test_link_that_was_public_before_links_were_reviewed(self):
        fx = self.fixture
        game = self.publish("Two Harmonics", ingest_path="external", external_url="https://school.example.org/harmonics",
                            runtime_type="external_launch", creation_type="simulation", html="")
        self.assertEqual(game["status"], "pending_review")
        with fx.db() as db:
            fx.write(db, "UPDATE games SET status='published',published_at=created_at,ownership_attested=0 WHERE id=?",
                     (game["id"],))
        self.assert_public(game)
        self.assertEqual(self.restart(), [game["id"]])
        game = self.game("Two Harmonics")
        self.assert_hidden(game)
        with fx.get(fx.admin, "/admin/games?status=links") as page:
            self.assertIn(b"Two Harmonics", page.data)
            self.assertIn(b"Was public before", page.data)
            self.assertNotIn(b"Already public", page.data)
        fx.post(fx.admin, f"/admin/games/{game['id']}/status", {
            "moderation": "approve_link", "serial": game["status_serial"], "version": game["current_version"]})
        self.assert_public(game)
        self.assertEqual(self.restart(), [])

    def test_waiting_link_of_a_service_that_is_accepted_now(self):
        fx = self.fixture
        game = self.publish("Moss Garden", ingest_path="external", external_url="https://moss-garden.vercel.app/",
                            runtime_type="external_launch", html="", client=fx.owner)
        self.assertEqual(game["status"], "published")
        with fx.db() as db:
            fx.write(db, "UPDATE games SET status='pending_review',published_at=NULL WHERE id=?", (game["id"],))
        game = self.game("Moss Garden")
        with fx.get(fx.admin, "/admin/games?status=links") as page:
            self.assertIn(b"Moss Garden", page.data)
        fx.post(fx.admin, f"/admin/games/{game['id']}/status", {
            "moderation": "approve_link", "serial": game["status_serial"], "version": game["current_version"]})
        self.assert_public(game)

    def test_unfinished_check(self):
        """Nothing was found, time ran out: the game waits for the second look and then goes live by itself."""
        from app.services import copyright_check, copyright_second_look as second
        fx = self.fixture
        game = self.publish("Long Winding Quiz")
        self.flag(game, wanted="published", findings=[
            {"sign": "unreadable", "strength": "maybe", "file": "index.html", "detail": "", "timeout": True}])
        self.assertEqual(self.restart(), [game["id"]])
        self.assert_hidden(self.game("Long Winding Quiz"))
        self.assertEqual(self.notice(game)["state"], "reading")
        with fx.db() as db:
            job = dict(fx.one(db, """SELECT c.id,c.game_id,c.version_number,g.public_id FROM copyright_checks c JOIN games g
                                     ON g.id=c.game_id WHERE g.id=? AND c.state='open'""", (game["id"],)))
            original = second._inputs(db, job)
        result = copyright_check.scan(None, original[0], game["current_version"], bans=original[2], owner_names=())
        from app.services.security import iso
        self.assertEqual(second._finish(job, original, result, iso()), "clear")
        self.assert_public(game)

    def test_the_older_rule_can_be_chosen(self):
        from app import config
        game = self.publish("Copper Bell Quiz")
        self.flag(game)
        with patch.object(config, "HOLD_FLAGGED_GAMES", False):
            self.assertEqual(self.restart(), [])
            self.assertEqual(self.game("Copper Bell Quiz")["status"], "published")
            self.assertEqual(self.notice(game)["state"], "quiet")
            seen = self.seen_by(self.fixture.guest, game)
            self.assertIn(f"/games/{game['slug']}", seen)
            self.assertNotIn("/api/library/catalogue", seen)
        self.assertEqual(self.restart(), [game["id"]])
        self.assert_hidden(self.game("Copper Bell Quiz"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
