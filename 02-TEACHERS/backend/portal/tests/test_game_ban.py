"""D94: staff can ban one game; the ban is recorded, the game leaves the site, and its pictures are fingerprinted."""
import io
import random
import unittest
import zipfile

from tests import test_security_remediation as security


def noisy_png(seed, size=96):
    """A made-up picture with enough detail to be fingerprinted (not flat, over 2 KB)."""
    from PIL import Image
    rng = random.Random(seed)
    picture = Image.new("RGB", (size, size))
    picture.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(size * size)])
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


def game_zip(picture):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.html", "<!doctype html><html><head><title>Pictures</title></head>"
                                       "<body><img src=\"art/hero.png\" alt=\"\"></body></html>")
        archive.writestr("art/hero.png", picture)
    return out.getvalue()


class GameBanTests(unittest.TestCase):
    """Uses the security fixture by composition, so its own tests are not collected a second time."""

    def setUp(self):
        self.f = security.SecurityRemediationTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def __getattr__(self, name):
        if name == "f":
            raise AttributeError(name)
        return getattr(self.f, name)

    def post_zip(self, client, title, picture):
        with self.post(client, "/dashboard/games/new", {
            "title": title, "ingest_path": "static_zip", "html": "",
            "package": (io.BytesIO(game_zip(picture)), "game.zip"),
            "licence_id": str(self.licence), "action": "publish", "ownership_attested": "1",
        }) as response:
            self.assertEqual(response.status_code, 302, response.data[:300])
        with self.db() as db:
            return dict(self.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))

    def ban(self, client, game, reason="pictures", note="The hero picture is from a film poster."):
        return self.post(client, f"/admin/games/{game['id']}/ban", {"reason": reason, "note": note})

    def test_a_banned_game_leaves_the_site_with_its_reason_and_fingerprints(self):
        game = self.post_zip(self.owner, "Hero Picture Game", noisy_png(1))
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 200)
        admin = self.login("operator")
        with self.ban(admin, game) as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            row = self.fetchone(db, "SELECT status, featured FROM games WHERE id=?", (game["id"],))
            ban = self.fetchone(db, "SELECT * FROM game_bans WHERE game_id=?", (game["id"],))
            marks = self.db_rows(db, "SELECT kind, path FROM banned_fingerprints WHERE game_id=?", (game["id"],))
            audit = self.fetchone(db, "SELECT action FROM audit_events WHERE action='admin.game_ban'")
        self.assertEqual(row["status"], "quarantined")
        self.assertEqual((ban["reason"], ban["note"], ban["owner_id"]),
                         ("pictures", "The hero picture is from a film poster.", self.ids["creator"]))
        self.assertIsNone(ban["lifted_at"])
        self.assertEqual(sorted(marks), [("dhash", "art/hero.png"), ("sha256", "art/hero.png")])
        self.assertTrue(audit)
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 404)
        # The teacher cannot put it back.
        with self.edit(game, "publish") as response:
            self.assertEqual(response.status_code, 403)
        # A second ban of the same game changes nothing.
        with self.ban(admin, game, reason="music") as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            self.assertEqual(self.fetchone(db, "SELECT COUNT(*) AS c FROM game_bans WHERE game_id=?",
                                           (game["id"],))["c"], 1)

    def test_the_ban_and_its_fingerprints_outlive_the_game(self):
        game = self.post_zip(self.owner, "Deleted Banned Game", noisy_png(2))
        with self.ban(self.login("operator"), game):
            pass
        with self.post(self.owner, f"/dashboard/games/{game['id']}/delete",
                       {"confirm_title": game["title"]}) as response:
            self.assertIn(response.status_code, (200, 302, 409), response.data[:200])
        from app.services import copyright_check
        with self.db() as db:
            self.assertEqual(copyright_check.strikes(db, self.ids["creator"]), 1)
            self.assertEqual(self.fetchone(db, "SELECT COUNT(*) AS c FROM banned_fingerprints WHERE game_id=?",
                                           (game["id"],))["c"], 2)

    def test_moderators_ban_but_only_admins_lift_a_ban(self):
        game = self.post_zip(self.owner, "Moderated Picture Game", noisy_png(3))
        moderator = self.login("moderator")
        with self.ban(moderator, game) as response:
            self.assertEqual(response.status_code, 302)
        with self.post(moderator, f"/admin/games/{game['id']}/unban") as response:
            self.assertEqual(response.status_code, 403)
        with self.post(self.login("operator"), f"/admin/games/{game['id']}/unban") as response:
            self.assertEqual(response.status_code, 302)
        with self.db() as db:
            self.assertEqual(self.fetchone(db, "SELECT status FROM games WHERE id=?", (game["id"],))["status"],
                             "published")
            self.assertIsNotNone(self.fetchone(db, "SELECT lifted_at FROM game_bans WHERE game_id=?",
                                               (game["id"],))["lifted_at"])
            self.assertEqual(self.fetchone(db, "SELECT COUNT(*) AS c FROM banned_fingerprints WHERE game_id=?",
                                           (game["id"],))["c"], 0)
        self.assertEqual(self.anon.get(f"/games/{game['slug']}").status_code, 200)

    def test_a_ban_needs_a_known_reason_staff_and_a_form_token(self):
        game = self.create_game("Plain Ban Fixture")
        admin = self.login("operator")
        with self.ban(admin, game, reason="looks-bad") as response:
            self.assertEqual(response.status_code, 400)
        with self.ban(self.owner, game) as response:
            self.assertEqual(response.status_code, 403)
        with self.ban(admin, {"id": 999999}) as response:
            self.assertEqual(response.status_code, 404)
        with admin.post(f"/admin/games/{game['id']}/ban", data={"reason": "pictures"}) as response:
            self.assertEqual(response.status_code, 400)
        with self.db() as db:
            self.assertIsNone(self.fetchone(db, "SELECT id FROM game_bans WHERE game_id=?", (game["id"],)))

    def db_rows(self, db, sql, args):
        from app.db import fetchall
        return [tuple(row) for row in fetchall(db, sql, args)]


if __name__ == "__main__":
    unittest.main()
