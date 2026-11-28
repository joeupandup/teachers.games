"""The Game carousel and the Class Cup (6 Nov 2026, the owner's names).

The owner prepares a special, debranded selection of games; an admin puts each one in the Game carousel
from the admin Games page. The Class Cup (/class-cup) plays only that selection, in a row on the board,
as one team match. Synthetic games and accounts only; nothing here touches a real database. The real
browser plays a whole Cup in scripts/verify_player_browser.mjs (class_cup_whole_match).
"""
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from test_home_page import function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
NODE = shutil.which("node") or "/usr/local/bin/node"
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
CREATOR_FIELDS = {"username", "display_name", "avatar_url", "creator_profile_url", "owner_id"}


class CarouselSelectionTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def switch(self, client, game, value):
        return self.fx.post(client, f"/admin/games/{game['id']}/status", {"carousel": value})

    def selection(self):
        response = self.fx.owner.get("/api/studio/carousel")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["games"]

    def test_migration_19_adds_one_empty_table_and_runs_twice_safely(self):
        from app.migrations import CAROUSEL_TABLES, MIGRATIONS, _m019_game_carousel
        self.assertIn((19, "game_carousel"), [migration[:2] for migration in MIGRATIONS])
        with self.fx.db() as db:
            _m019_game_carousel(db)
            _m019_game_carousel(db)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_carousel").fetchone()[0], 0)
        script = (PORTAL / "scripts/rollback_carousel_table.py").read_text()
        self.assertIn('CAROUSEL_TABLES = ("game_carousel",)', script)
        self.assertEqual(CAROUSEL_TABLES, ("game_carousel",))

    def test_only_an_admin_can_put_a_game_in_the_carousel_and_it_is_audited(self):
        game = self.fx.create_game(title="Cup Word Wheel")
        moderator = self.fx.login("moderator")
        for client, refused in ((self.fx.owner, (302, 403, 404)), (moderator, (403,))):
            with self.switch(client, game, "1") as response:
                self.assertIn(response.status_code, refused)
        self.assertEqual(self.selection(), [])
        with moderator.get("/admin/games") as page:
            self.assertNotIn('name="carousel"', page.get_data(as_text=True), "moderators do not see the switch")
        admin = self.fx.login("operator")
        with self.fx.post(admin, f"/admin/games/{game['id']}/status", {"carousel": "maybe"}) as response:
            self.assertEqual(response.status_code, 400)
        with self.switch(admin, game, "1") as response:
            self.assertEqual(response.status_code, 302)
        with self.switch(admin, game, "1") as response:
            self.assertEqual(response.status_code, 302, "switching it on twice keeps one row")
        self.assertEqual([item["slug"] for item in self.selection()], [game["slug"]])
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_carousel").fetchone()[0], 1)
            audit = db.execute("SELECT meta_json FROM audit_events WHERE action='admin.game_status' ORDER BY id DESC").fetchone()[0]
        self.assertEqual(json.loads(audit)["carousel"], "1")
        with self.switch(admin, game, "0") as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.selection(), [])
        with admin.get("/admin/games") as page:
            self.assertIn('name="carousel"', page.get_data(as_text=True))

    def test_the_selection_is_debranded_and_only_published(self):
        admin = self.fx.login("operator")
        shown = self.fx.create_game(title="Cup Quiz Climb")
        hidden = self.fx.create_game(title="Cup Pair Hunt")
        for game in (shown, hidden):
            with self.switch(admin, game, "1"):
                pass
        self.fx.moderate(hidden, "unpublished")
        games = self.selection()
        self.assertEqual([item["title"] for item in games], ["Cup Quiz Climb"])
        self.assertEqual(set(games[0]), {"slug", "title", "summary", "thumbnail", "external"})
        self.assertFalse(CREATOR_FIELDS & set(games[0]))
        # The Class Cup is for signed-in teachers only (the owner's choice, 6 Nov 2026).
        for path in ("/api/library/carousel", "/api/studio/carousel"):
            with self.fx.anon.get(path) as response:
                self.assertEqual(response.status_code, 401, path)
        with self.fx.owner.get("/api/library/carousel") as response:
            self.assertEqual(response.status_code, 401, "the public API never lists it")

    def test_deleting_a_game_takes_it_out_of_the_carousel(self):
        admin = self.fx.login("operator")
        game = self.fx.create_game(title="Cup Sorting Baskets")
        with self.switch(admin, game, "1"):
            pass
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/delete", {"confirm_title": game["title"], "confirm": game["title"]}) as response:
            self.assertIn(response.status_code, (302, 303))
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_carousel WHERE game_id=?", (game["id"],)).fetchone()[0], 0)

    def test_the_class_cup_needs_a_teacher_account_and_is_in_the_games_menu(self):
        with self.fx.anon.get("/class-cup") as response:
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login?next=/class-cup", response.headers["Location"])
        with self.fx.owner.get("/class-cup") as response:
            self.assertEqual(response.status_code, 200)
        with self.fx.anon.get("/login") as response:
            self.assertIn('href="/class-cup', response.get_data(as_text=True), "the Games menu offers the Class Cup")


class CarouselRollbackTests(unittest.TestCase):
    def test_dry_run_export_and_drop_touch_only_the_carousel(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        database = folder / "portal.sqlite3"
        db = sqlite3.connect(database)
        db.executescript("""CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT);
            INSERT INTO schema_migrations VALUES (18,'stars_and_comments','x'),(19,'game_carousel','x');
            CREATE TABLE games (id INTEGER PRIMARY KEY, title TEXT); INSERT INTO games VALUES (7,'Kept');
            CREATE TABLE game_carousel (game_id INTEGER PRIMARY KEY, added_by INTEGER, added_at TEXT);
            INSERT INTO game_carousel VALUES (7, 1, '2026-11-06');""")
        db.commit(); db.close()
        script = [sys.executable, str(PORTAL / "scripts/rollback_carousel_table.py"), "--sqlite", str(database)]
        dry = json.loads(subprocess.run(script, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(dry, {"tables": {"game_carousel": 1}, "missing": [], "ledger_row_19": True, "dropped": False, "exported": None})
        refused = subprocess.run(script + ["--drop"], capture_output=True, text=True)
        self.assertNotEqual(refused.returncode, 0)
        export = folder / "carousel.json"
        done = json.loads(subprocess.run(script + ["--export", str(export), "--drop", "--confirm", "drop game carousel"],
                                         capture_output=True, text=True, check=True).stdout)
        self.assertTrue(done["dropped"])
        self.assertEqual(json.loads(export.read_text())["game_carousel"][0]["game_id"], 7)
        db = sqlite3.connect(database)
        self.assertEqual(db.execute("SELECT title FROM games").fetchall(), [("Kept",)])
        self.assertEqual(db.execute("SELECT version FROM schema_migrations").fetchall(), [(18,)])
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='game_carousel'").fetchone())
        db.close()


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class CupScriptTests(unittest.TestCase):
    """Rules the Cup must keep, read from the real carousel.js."""

    def setUp(self):
        self.script = (REVIVAL / "carousel.js").read_text(encoding="utf-8")

    def test_it_plays_the_owners_selection_never_a_lesson_or_creator_names(self):
        self.assertIn("api('carousel')", self.script)
        self.assertNotIn("lesson?games=", self.script)
        self.assertNotRegex(self.script, r"display_name|username|byName")

    def test_nothing_about_pupils_leaves_the_board(self):
        self.assertNotRegex(self.script, r"\bfetch\([^)]*(?:points|score|cup)", "scores are never sent anywhere")
        self.assertIn("KEEP_MS = 12 * 3600e3", self.script)
        self.assertNotIn("style=", self.script.replace("style.setProperty", ""), "no inline styles: the page's policy blocks them")

    def test_every_phrase_exists_in_all_ten_languages(self):
        keys = set(re.findall(r"\b(?:T|text|A)\('((?:[^'\\]|\\.)*)'", self.script))
        keys |= {name for name, _ in re.findall(r"\['([A-Z][a-z]+ team)', '(\w+)'\]", self.script)}
        keys |= {"Whole class", "Class v teacher", "Our class", "The class", "The teacher", "Final round", "Carry on", "Pause"}
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            missing = sorted(key for key in keys if key not in catalog)
            self.assertEqual(missing, [], locale)


if __name__ == "__main__":
    unittest.main()
