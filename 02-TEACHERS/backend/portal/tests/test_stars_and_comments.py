"""Game stars and per-game comments (v2.2.2.0, migration 18).

A star is one tap: star a game, tap again to take the star back, and every
game shows how many stars it has. There is no 1-5 scale or average.

Synthetic teachers, visitors and games only. Nothing here touches a real database.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
INTERFACE_KEYS = (
    "{count} merits", "Give this game a merit", "Take back your merit", "Play the game first, then give it a merit.",
    "You can't give your own game a merit.", "Too many merits. Please wait and try again.",
    "Comments", "No comments yet. Share how it went in your class.", "Add a comment",
    "Comments are checked before they appear. Please don't include pupils' names, contact details or links.",
    "Post comment", "{count} / {max}", "Sign in to comment", "Waiting for a quick check", "Your comment is posted.",
    "Report this comment", "Report comment", "Unkind or rude", "Shares personal information", "Spam or advertising",
    "Something else", "Delete comment", "Delete this comment?", "Show more comments", "Your comment was deleted.",
    "Sign in to comment.", "Write a little more before posting.",
    "A comment can be 1,000 characters or fewer.", "Links can't be posted in comments.",
    "Please remove contact details such as email addresses or phone numbers.",
    "Too many comments. Please wait and try again.", "This comment was not found.", "Choose a reason for your report.",
    "Merits and comments",
    # Reused phrases the new interface depends on.
    "Creator", "Reason", "Cancel", "Send report", "Thank you. Your report has been sent for review.",
    "Too many reports. Please try again later.",
    # The comment form's own thank-you: the older rating dialog's phrase says "opinion" in ko and vi.
    "Thanks! Your comment will show after a quick check.",
)
# Text this release had before its final design: the 1-5 rating (the owner asked for one star and
# a count instead), the "not found" reply that removing a star no longer sends, the sign-in button
# of the teacher recommendation panel, which the owner had removed from game pages, and the "star"
# wording itself, which the owner renamed to "merit" (6 Nov 2026).
RETIRED_KEYS = (
    "Ratings", "{count} ratings", "No ratings yet", "The average appears after 3 ratings.", "Your rating",
    "How was it? Tap a star.", "Play the game first, then rate it.", "Visitors will rate your game here.",
    "{average} out of 5", "Choose from 1 to 5 stars.", "Star ratings and comments", "This star was not found.",
    "Teachers: sign in to recommend it",
    "{count} stars", "Star this game", "Remove your star", "Play the game first, then star it.",
    "You can't star your own game.", "Too many stars. Please wait and try again.", "Stars and comments",
)
SERVER_KEYS = (
    "admin.nav.feedback", "admin.feedback.heading", "admin.feedback.lede", "admin.feedback.pending",
    "admin.feedback.visible", "admin.feedback.hidden", "admin.feedback.empty", "admin.feedback.comment",
    "admin.feedback.teacher", "admin.feedback.reports", "admin.feedback.reasonNew", "admin.feedback.reasonReported",
    "admin.feedback.approve", "admin.feedback.hide", "admin.feedback.delete", "admin.feedback.updated",
    "admin.feedback.starsHeading", "admin.feedback.starsLede", "admin.feedback.votes",
    "admin.feedback.visitorVotes", "admin.feedback.hiddenVotes", "admin.feedback.since",
    "admin.feedback.hideVisitors", "admin.feedback.restoreVotes", "admin.feedback.noVotes",
)
LINKS = "Links can't be posted in comments."
CONTACT = "Please remove contact details such as email addresses or phone numbers."
STAR_COLUMNS = {"id", "game_id", "voter_kind", "voter_hash", "user_id", "status", "created_at", "updated_at"}


class StarAndCommentTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    # --- helpers -----------------------------------------------------------
    def add_teacher(self, username, role="teacher"):
        now = "2026-11-05T00:00:00Z"
        with self.fx.db() as db:
            hashed = self.fx.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (self.fx.ids["creator"],))["password_hash"]
            cursor = self.fx.execute(db, """INSERT INTO users
                (username,email,password_hash,display_name,role,status,email_verified_at,auth_version,created_at,updated_at)
                VALUES (?,?,?,?,?,'active',?,1,?,?)""", (username, f"{username}@example.test", hashed, username, role, now, now, now))
            return cursor.lastrowid

    def teacher(self, username):
        self.add_teacher(username)
        return self.fx.login(username)

    def browser(self):
        return self.fx.app.test_client()

    def play(self, client, game):
        with client.get(f"/games/{game['slug']}/play") as response:
            self.assertEqual(response.status_code, 200)

    def star(self, client, game):
        return self.fx.post(client, f"/api/community/game/{game['slug']}/stars")

    def unstar(self, client, game):
        return self.fx.post(client, f"/api/community/game/{game['slug']}/stars/delete")

    def public_stars(self, game):
        response = self.fx.anon.get(f"/api/library/game/{game['slug']}/ratings")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["stars"]

    def studio_stars(self, client, game):
        response = client.get(f"/api/studio/game/{game['slug']}/ratings")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["stars"]

    def card(self, game):
        cards = self.fx.anon.get("/api/library/catalogue?sort=newest").get_json()["games"]
        return next(item for item in cards if item["slug"] == game["slug"])

    def comment(self, client, game, body):
        return self.fx.post(client, f"/api/community/game/{game['slug']}/comments", {"body": body})

    def listing(self, game, client=None):
        prefix = "/api/studio" if client else "/api/library"
        response = (client or self.fx.anon).get(f"{prefix}/game/{game['slug']}/comments")
        self.assertEqual(response.status_code, 200, response.data[:200])
        return response.get_json()

    def moderator(self):
        if not hasattr(self, "_moderator"):
            self._moderator = self.fx.login("moderator")
        return self._moderator

    def moderate_comment(self, comment_id, action):
        return self.fx.post(self.moderator(), f"/admin/feedback/comments/{comment_id}", {"action": action})

    def count(self, sql, args=()):
        with self.fx.db() as db:
            return db.execute(sql, args).fetchone()[0]

    def load_rollback_script(self):
        spec = importlib.util.spec_from_file_location("rollback_feedback_tables", PORTAL / "scripts/rollback_feedback_tables.py")
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        return script

    # --- migration and reversal --------------------------------------------
    def test_migration18_is_additive_idempotent_and_emits_mariadb_ddl(self):
        from app.migrations import FEEDBACK_TABLES, MIGRATIONS, _m018_stars_and_comments

        self.assertIn((18, "stars_and_comments"), [entry[:2] for entry in MIGRATIONS])
        game = self.fx.create_game(title="Migration fixture")
        tables = ("users", "games", "game_versions", "game_ratings", "game_plays")
        with self.fx.db() as db:
            before = {name: [tuple(row) for row in db.execute(f"SELECT * FROM {name}")] for name in tables}
            _m018_stars_and_comments(db)
            _m018_stars_and_comments(db)
            self.assertEqual(before, {name: [tuple(row) for row in db.execute(f"SELECT * FROM {name}")] for name in tables})
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue(set(FEEDBACK_TABLES) <= names)
            for name in FEEDBACK_TABLES:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0], 0, name)
            indexes = {row[1] for row in db.execute("PRAGMA index_list(game_comments)")}
            self.assertTrue({"idx_comment_game_status", "idx_comment_queue", "idx_comment_user"} <= indexes)
            star_indexes = {row[1] for row in db.execute("PRAGMA index_list(game_stars)")}
            self.assertTrue({"idx_star_game_status", "idx_star_user"} <= star_indexes)
            self.assertEqual({row[1] for row in db.execute("PRAGMA table_info(game_stars)")}, STAR_COLUMNS)
            self.assertEqual({row[1] for row in db.execute("PRAGMA table_info(game_star_totals)")},
                             {"game_id", "star_count", "updated_at"})
        self.assertTrue(game["id"])

        class MariaDBDDL:
            dialect_name = "mysql"

            def __init__(self):
                self.statements = []

            def execute(self, sql, *args):
                self.statements.append(sql)
                return self

            def fetchall(self):
                return []

            def fetchone(self):
                return None

        fake = MariaDBDDL()
        _m018_stars_and_comments(fake)
        ddl = "\n".join(fake.statements)
        self.assertEqual(ddl.count("CREATE TABLE IF NOT EXISTS"), 4)
        self.assertEqual(ddl.count("ENGINE=InnoDB"), 4)
        self.assertIn("BIGINT UNSIGNED", ddl)
        for forbidden in ("DELETE", "UPDATE", "DROP", "ALTER", "INSERT"):
            self.assertNotIn(forbidden, ddl)

        self.assertEqual(tuple(self.load_rollback_script().FEEDBACK_TABLES), tuple(FEEDBACK_TABLES))

    def test_rollback_script_exports_then_drops_only_the_feedback_tables(self):
        game = self.fx.create_game(title="Rollback fixture")
        visitor = self.browser()
        self.play(visitor, game)
        self.assertEqual(self.star(visitor, game).status_code, 200)
        teacher = self.teacher("rollbackteacher")
        self.assertEqual(self.comment(teacher, game, "Our class enjoyed the rocket round.").status_code, 201)
        database = os.environ["DATABASE_PATH"]
        script = [sys.executable, "-B", str(PORTAL / "scripts/rollback_feedback_tables.py"), "--sqlite", database]
        environment = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}

        dry = subprocess.run(script, capture_output=True, text=True, env=environment, timeout=60)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        report = json.loads(dry.stdout)
        self.assertEqual(report["tables"]["game_stars"], 1)
        self.assertEqual(report["tables"]["game_comments"], 1)
        self.assertFalse(report["dropped"])
        self.assertTrue(report["ledger_row_18"])

        refused = subprocess.run(script + ["--drop"], capture_output=True, text=True, env=environment, timeout=60)
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_comments"), 1)

        users = self.count("SELECT COUNT(*) FROM users")
        games = self.count("SELECT COUNT(*) FROM games")
        with tempfile.TemporaryDirectory() as folder:
            export = Path(folder) / "feedback.json"
            done = subprocess.run(script + ["--export", str(export), "--drop", "--confirm", "drop stars and comments"],
                                  capture_output=True, text=True, env=environment, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            saved = json.loads(export.read_text())
            self.assertEqual(saved["game_comments"][0]["body"], "Our class enjoyed the rocket round.")
            self.assertEqual((saved["game_stars"][0]["voter_kind"], saved["game_stars"][0]["status"]), ("visitor", "active"))
            self.assertEqual(saved["game_star_totals"][0]["star_count"], 1)
            self.assertEqual(export.stat().st_mode & 0o777, 0o600)
            again = subprocess.run(script + ["--export", str(export)], capture_output=True, text=True, env=environment, timeout=60)
            self.assertNotEqual(again.returncode, 0, "an existing export file must never be overwritten")
        with self.fx.db() as db:
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertFalse(names & {"game_stars", "game_star_totals", "game_comments", "game_comment_reports"})
            self.assertIsNone(db.execute("SELECT version FROM schema_migrations WHERE version=18").fetchone())
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], users)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], games)
            from app.migrations import run_migrations
            self.assertEqual(run_migrations(db), [18])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_comments").fetchone()[0], 0)

    # --- stars -------------------------------------------------------------
    def test_visitor_must_play_first_and_keeps_one_star_per_browser(self):
        game = self.fx.create_game(title="Stars visitor")
        visitor = self.browser()
        refused = self.star(visitor, game)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.get_json()["error"], "Play the game first, then give it a merit.")
        self.assertEqual(self.studio_stars(visitor, game),
                         {"count": 0, "viewer": {"can_star": False, "reason": "not_played", "starred": False, "held": False}})
        self.play(visitor, game)
        saved = self.star(visitor, game)
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual(saved.get_json(),
                         {"count": 1, "viewer": {"can_star": True, "reason": None, "starred": True, "held": False}})
        cookie = visitor.get_cookie("cbg_rater", path="/")
        self.assertIsNotNone(cookie)
        self.assertTrue(cookie.http_only)
        self.assertEqual(cookie.same_site, "Lax")
        again = self.star(visitor, game).get_json()
        self.assertEqual((again["count"], again["viewer"]["starred"]), (1, True), "starring twice changes nothing")
        with self.fx.db() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM game_stars WHERE game_id=?", (game["id"],))]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["voter_kind"], rows[0]["user_id"], rows[0]["status"]), ("visitor", None, "active"))
        self.assertRegex(rows[0]["voter_hash"], r"^[0-9a-f]{64}$")
        self.assertNotIn(cookie.value, json.dumps(rows))
        self.assertEqual(set(rows[0]), STAR_COLUMNS)
        self.assertEqual(self.public_stars(game), {"count": 1})

    def test_tapping_again_removes_the_star_and_cards_show_the_count(self):
        game = self.fx.create_game(title="Stars toggle")
        visitors = []
        for number in range(3):
            visitor = self.browser()
            self.play(visitor, game)
            self.assertEqual(self.star(visitor, game).get_json()["count"], number + 1)
            visitors.append(visitor)
        self.assertEqual(self.card(game)["stars"], {"count": 3})
        removed = self.unstar(visitors[0], game)
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.get_json(),
                         {"count": 2, "viewer": {"can_star": True, "reason": None, "starred": False, "held": False}})
        # Removing again (a page left open in another tab) is not an error: the reply is the true state.
        again = self.unstar(visitors[0], game)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.get_json(),
                         {"count": 2, "viewer": {"can_star": True, "reason": None, "starred": False, "held": False}})
        stranger = self.unstar(self.browser(), game)
        self.assertEqual((stranger.status_code, stranger.get_json()["count"], stranger.get_json()["viewer"]["starred"]),
                         (200, 2, False), "a browser without a star has nothing to remove")
        self.assertEqual(self.star(visitors[0], game).get_json()["count"], 3, "a removed star can be given again")
        for visitor in visitors:
            self.assertEqual(self.unstar(visitor, game).status_code, 200)
        self.assertEqual(self.public_stars(game), {"count": 0})
        self.assertNotIn("stars", self.card(game), "games without stars show no star line")
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_stars"), 0)

    def test_creator_cannot_star_and_unchecked_or_draft_stars_are_refused(self):
        game = self.fx.create_game(title="Stars refusals")
        draft = self.fx.create_game(title="Stars draft", action="draft")
        self.play(self.fx.owner, game)
        own = self.star(self.fx.owner, game)
        self.assertEqual(own.status_code, 403)
        self.assertEqual(own.get_json()["error"], "You can't give your own game a merit.")
        self.assertEqual(self.studio_stars(self.fx.owner, game)["viewer"]["reason"], "own_game")
        visitor = self.browser()
        self.play(visitor, game)
        unchecked = visitor.post(f"/api/community/game/{game['slug']}/stars")
        self.assertEqual(unchecked.status_code, 400)
        refused = self.star(visitor, draft)
        self.assertEqual((refused.status_code, refused.get_json()["error"]), (404, "This game is not available."))
        self.assertEqual(self.fx.anon.get(f"/api/library/game/{draft['slug']}/ratings").status_code, 404)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_stars"), 0)

    def test_signing_in_replaces_the_browser_star_with_the_teacher_star(self):
        game = self.fx.create_game(title="Stars merge")
        self.add_teacher("mergeteacher")
        client = self.browser()
        self.play(client, game)
        self.assertEqual(self.star(client, game).status_code, 200)
        with self.fx.post(client, "/login", {"login": "mergeteacher", "password": fixtures.PASSWORD}) as response:
            self.assertEqual(response.status_code, 302)
        self.play(client, game)
        saved = self.star(client, game)
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual((saved.get_json()["count"], saved.get_json()["viewer"]["starred"]), (1, True))
        with self.fx.db() as db:
            rows = [dict(row) for row in db.execute("SELECT voter_kind, user_id FROM game_stars WHERE game_id=?", (game["id"],))]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["voter_kind"], "account")
        self.assertIsNotNone(rows[0]["user_id"])
        self.assertEqual(self.count("SELECT COUNT(*) FROM audit_events WHERE action='stars.star'"), 1)
        self.assertEqual(self.unstar(client, game).get_json()["count"], 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM audit_events WHERE action='stars.unstar'"), 1)

    def test_moderators_hide_and_restore_visitor_stars_and_restarring_stays_hidden(self):
        game = self.fx.create_game(title="Stars moderation")
        visitors = []
        for _ in range(3):
            visitor = self.browser()
            self.play(visitor, game)
            self.assertEqual(self.star(visitor, game).status_code, 200)
            visitors.append(visitor)
        teacher = self.teacher("starteacher")
        self.play(teacher, game)
        self.assertEqual(self.star(teacher, game).status_code, 200)
        self.assertEqual(self.public_stars(game), {"count": 4})
        url = f"/admin/feedback/stars/{game['id']}"
        self.assertEqual(self.fx.post(teacher, url, {"action": "hide_visitor_votes"}).status_code, 403)
        self.assertEqual(self.fx.post(self.moderator(), url, {"action": "nonsense"}).status_code, 400)
        self.assertEqual(self.fx.post(self.moderator(), url, {"action": "hide_visitor_votes", "since": "not-a-date"}).status_code, 400)
        self.assertEqual(self.fx.post(self.moderator(), url, {"action": "hide_visitor_votes"}).status_code, 302)
        self.assertEqual(self.public_stars(game), {"count": 1}, "the teacher's star stays")
        self.assertEqual(self.star(visitors[0], game).status_code, 200)
        self.assertEqual(self.public_stars(game), {"count": 1})
        page = self.moderator().get("/admin/feedback").get_data(as_text=True)
        self.assertIn(game["title"], page)
        self.assertIn("Hidden merits", page)
        self.assertIn("Restore hidden merits", page)
        self.assertNotIn("Average", page)
        self.assertEqual(self.fx.post(self.moderator(), url, {"action": "restore_votes"}).status_code, 302)
        self.assertEqual(self.public_stars(game), {"count": 4})
        self.assertEqual(self.fx.post(self.moderator(), "/admin/feedback/stars/999999", {"action": "restore_votes"}).status_code, 404)
        self.assertEqual(self.count("SELECT COUNT(*) FROM audit_events WHERE action='stars.moderate'"), 2)

    def test_simultaneous_stars_keep_every_browser_and_an_exact_total(self):
        game = self.fx.create_game(title="Stars concurrency")
        clients = [self.browser() for _ in range(6)]
        for client in clients:
            self.play(client, game)
        tokens = [self.fx.csrf(client) for client in clients]
        ready = threading.Barrier(len(clients))

        def save(index):
            ready.wait(timeout=10)
            with clients[index].post(f"/api/community/game/{game['slug']}/stars",
                                     data={"csrf_token": tokens[index]}) as response:
                return response.status_code

        with ThreadPoolExecutor(max_workers=len(clients)) as executor:
            self.assertEqual(list(executor.map(save, range(len(clients)))), [200] * len(clients))
        with self.fx.db() as db:
            totals = self.fx.fetchone(db, "SELECT * FROM game_star_totals WHERE game_id=?", (game["id"],))
            rows = db.execute("SELECT COUNT(*) FROM game_stars WHERE game_id=?", (game["id"],)).fetchone()[0]
        self.assertEqual((totals["star_count"], rows), (6, 6))

    def test_one_network_can_give_only_so_many_stars_an_hour(self):
        from app.services import stars

        game = self.fx.create_game(title="Stars limit")
        visitor = self.browser()
        self.play(visitor, game)
        self.assertEqual(self.star(visitor, game).status_code, 200)
        with mock.patch.object(stars, "STAR_LIMIT", 4):
            codes = []
            for _ in range(4):
                browser = self.browser()
                self.play(browser, game)
                codes.append(self.star(browser, game).status_code)
        # The star above shares this address and game: the address+game key allows three an hour.
        self.assertEqual(codes, [200, 200, 429, 429])
        self.assertEqual(self.public_stars(game), {"count": 3})
        with mock.patch.object(stars, "STAR_LIMIT", 4):
            browser = self.browser()
            self.play(browser, game)
            limited = self.star(browser, game)
        self.assertEqual(limited.get_json()["error"], "Too many merits. Please wait and try again.")

    def test_taps_refused_before_playing_do_not_use_up_the_network_budget(self):
        # Regression from the review of the single star (6 Nov 2026): refusals used to be counted
        # before the eligibility check, so a lab of pupils tapping before playing blocked real stars.
        from app.services import stars

        warm_up = self.fx.create_game(title="Stars budget warm-up")
        game = self.fx.create_game(title="Stars budget")
        pupils = [self.browser() for _ in range(3)]
        with mock.patch.object(stars, "STAR_LIMIT", 6):  # three per address and game
            for pupil in pupils:
                self.play(pupil, warm_up)  # the session now has a rater token
                for _ in range(3):
                    refused = self.star(pupil, game)
                    self.assertEqual((refused.status_code, refused.get_json()["error"]),
                                     (403, "Play the game first, then give it a merit."))
            for pupil in pupils:
                self.play(pupil, game)
                self.assertEqual(self.star(pupil, game).status_code, 200)
        self.assertEqual(self.public_stars(game), {"count": 3})
        own = self.fx.create_game(title="Stars budget own game")
        self.play(self.fx.owner, own)
        with mock.patch.object(stars, "STAR_LIMIT", 6):
            for _ in range(5):
                self.assertEqual(self.star(self.fx.owner, own).status_code, 403)
            visitor = self.browser()
            self.play(visitor, own)
            self.assertEqual(self.star(visitor, own).status_code, 200, "the creator's refused taps cost nothing")

    def test_the_creator_list_shows_star_counts_not_recommendations(self):
        game = self.fx.create_game(title="Stars on my creations")
        visitor = self.browser()
        self.play(visitor, game)
        self.assertEqual(self.star(visitor, game).status_code, 200)
        response = self.fx.owner.get("/api/studio/dashboard")
        self.assertEqual(response.status_code, 200)
        mine = next(item for item in response.get_json()["games"] if item["slug"] == game["slug"])
        self.assertEqual(mine["stars"], {"count": 1})
        self.assertNotIn("owner_view", mine)

    def test_teacher_recommendations_reach_no_public_page_or_order(self):
        # The owner removed recommendations (6 Nov 2026); a review found they still sorted the catalogue,
        # filled the lesson builder's tooltips and sat in the public game data. The rows stay stored.
        from app.services import ratings

        game = self.fx.create_game(title="No recommendations here")
        other = self.fx.create_game(title="No recommendations there")
        # Three stored recommendations, enough to have shown numbers before, and opens that disagree
        # with the publish order so "Most opened" cannot pass for "Newest".
        teachers = [self.add_teacher(f"oldrecommender{number}") for number in range(3)]
        now = "2026-11-06T00:00:00Z"
        with self.fx.db() as db:
            db.execute("UPDATE games SET play_count=9, published_at='2026-01-01T00:00:00Z' WHERE id=?", (game["id"],))
            db.execute("UPDATE games SET play_count=0, published_at='2026-02-01T00:00:00Z' WHERE id=?", (other["id"],))
            version = self.fx.fetchone(db, "SELECT id FROM game_versions WHERE game_id=?", (game["id"],))["id"]
            for teacher in teachers:
                self.fx.execute(db, """INSERT INTO game_ratings
                    (game_id,user_id,version_id,recommend,age_band,comment,comment_lang,comment_status,
                     status,creator_reply,created_at,updated_at)
                    VALUES (?,?,?,1,'7-9','Lovely for revision.','en','visible','active','',?,?)""",
                    (game["id"], teacher, version, now, now))
            ratings.recompute_totals(db, game["id"])
            self.assertEqual(ratings.card_ratings(db, [game["id"]])[game["id"]]["state"], "rated", "the rows are stored")
        for prefix, client in (("/api/library", self.fx.anon), ("/api/studio", self.fx.owner)):
            body = client.get(f"{prefix}/game/{game['slug']}/ratings").get_json()
            self.assertEqual(set(body), {"stars"}, prefix)
            self.assertNotIn("Lovely for revision.", json.dumps(body))
        cards = self.fx.anon.get("/api/library/catalogue?sort=newest").get_json()["games"]
        self.assertTrue(cards)
        self.assertFalse(any("rating" in card for card in cards))
        legacy = self.fx.anon.get("/api/library/catalogue?sort=recommended").get_json()
        popular = self.fx.anon.get("/api/library/catalogue?sort=popular").get_json()["games"]
        self.assertEqual(legacy["filters"]["sort"], "popular")
        self.assertEqual([card["slug"] for card in legacy["games"]], [card["slug"] for card in popular])
        self.assertEqual([card["slug"] for card in legacy["games"]][:2], [game["slug"], other["slug"]])
        lesson = self.fx.anon.get("/api/library/lesson-search?q=recommendations").get_json()
        self.assertEqual(lesson["filters"]["sort"], "popular")
        self.assertEqual([row["slug"] for row in lesson["games"]], [game["slug"], other["slug"]])
        self.assertFalse(any("recommend_count" in row for row in lesson["games"]))
        for name in ("app.js", "lessons.js"):
            script = (PORTAL / "app/static/revival" / name).read_text()
            self.assertNotIn("teachers recommend", script, name)
            self.assertNotIn("'recommended'", script, name)
        gate = (PORTAL / "scripts/verify_player_browser.mjs").read_text()
        self.assertNotIn("open-rating\"]').click", gate)
        self.assertIn("revival_first_play_star_and_pending_comment", gate)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_cap_levels_up_with_the_star_count(self):
        # Runs the real cap functions from app.js. The owner's chart (6 Nov 2026): a charcoal cap at 0,
        # green from 1, red from 10, bronze with a one-band tassel from 50, silver with a two-band
        # tassel from 100 and gold with a three-band tassel from 500.
        source = (PORTAL / "app/static/revival/app.js").read_text()
        functions = source[source.index("const CAP_TIERS="):source.index("function starButton(){")]
        script = functions + """
const esc=v=>String(v);const T=(key,params)=>key.replace('{count}',params.count);
const out={};
for(const count of [0,1,9,10,49,50,99,100,499,500,5000,1000000,-3]){const html=starCap(count);
  out[count]={level:(html.match(/class="star-cap cap-([a-z]+)"/)||[])[1],svgs:(html.match(/<svg /g)||[]).length,
    bands:(html.match(/fill="#fff4dc"/g)||[]).length,tassel:/<circle /.test(html),height:(html.match(/ height="([0-9.]+)em"/)||[])[1],
    shine:html.match(/radialGradient id="([^"]+)"/)[1],uses:html.match(/fill="url\\(#([^)]+)\\)"/)[1]};}
out.again=starCap(52).match(/radialGradient id="([^"]+)"/)[1];
out.noBadge=starBadge({stars:{count:0}});
out.badge=starBadge({stars:{count:52}});
console.log(JSON.stringify(out));"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        chart = {
            "-3": ("charcoal", 0), "0": ("charcoal", 0), "1": ("green", 0), "9": ("green", 0),
            "10": ("red", 0), "49": ("red", 0), "50": ("bronze", 1), "99": ("bronze", 1),
            "100": ("silver", 2), "499": ("silver", 2), "500": ("gold", 3), "5000": ("gold", 3),
            "1000000": ("gold", 3),
        }
        for count, (level, bands) in chart.items():
            got = out[count]
            self.assertEqual(got["level"], level, f"{count} merits should show the {level} cap")
            self.assertEqual(got["bands"], bands, f"{count} merits: {bands} tassel bands")
            self.assertEqual(got["tassel"], bands > 0, f"{count} merits: tassel only from bronze up")
            self.assertEqual(got["svgs"], 1, f"{count}: always one cap")
            self.assertEqual(got["height"], "1.5", f"{count}: every cap is the same height")
            self.assertEqual(got["shine"], got["uses"], f"{count}: the board uses its own shine")
        shines = [got["shine"] for key, got in out.items() if isinstance(got, dict)] + [out["again"]]
        self.assertEqual(len(shines), len(set(shines)), "each cap's shine has its own id, so caps never borrow another's")
        self.assertEqual(out["noBadge"], "", "games without stars show no cap line")
        self.assertIn("cap-bronze", out["badge"])
        self.assertIn("52 merits", out["badge"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_your_own_star_shows_as_a_sticker_on_the_cap_not_only_as_a_colour(self):
        # Review of the caps (6 Nov 2026): the cap follows the game's count, so the viewer's own star
        # needs a cue of its own that is not just the button's tint. A small star is pinned on the cap
        # once you have starred the game. Cards never show it, and the cards leave room for the tassel.
        import re
        source = (PORTAL / "app/static/revival/app.js").read_text()
        functions = source[source.index("const CAP_TIERS="):source.index("function paintStars(){")]
        script = functions + """
const esc=v=>String(v);const T=(key,params)=>key.replace('{count}',params.count);
const A=(key,params)=>'aria-label="'+key.replace('{count}',params&&params.count)+'"';
let currentRatings=null;const page=(count,viewer)=>{currentRatings={stars:{count,viewer}};return starButton();};
const has=html=>/class="cap-mine"/.test(html);
console.log(JSON.stringify({
  mine:has(page(57,{starred:true,can_star:true})),notMine:has(page(57,{starred:false,can_star:true})),
  onClass:/star-toggle on"/.test(page(57,{starred:true,can_star:true})),
  ownGame:has(page(57,{starred:false,reason:'own_game'})),
  card:has(starBadge({stars:{count:57}})),zero:has(page(0,{starred:false,can_star:true})),
  sticker:has(starCap(600,true)),plain:has(starCap(600))}));"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertTrue(out["mine"] and out["onClass"], "a starred game shows the star sticker on the cap")
        self.assertFalse(out["notMine"], "no sticker until the viewer stars the game")
        self.assertFalse(out["ownGame"], "creators never see a sticker on their own game")
        self.assertFalse(out["zero"])
        self.assertFalse(out["card"], "cards show the game's level, never the viewer's own star")
        self.assertTrue(out["sticker"])
        self.assertFalse(out["plain"])
        # The longest tassel hangs below the cap's box; the card line must leave room so the first tag
        # under it never covers the tassel.
        css = (PORTAL / "app/static/revival/styles.css").read_text()
        box = [float(v) for v in re.search(r'viewBox="(-?[0-9.]+) (-?[0-9.]+) ([0-9.]+) ([0-9.]+)" width="[0-9.]+em" height="1\.5em"', source).groups()]
        lowest = max(int(b) for b in re.findall(r"bottom:(\d+),a:", source)) + 4
        card_px = float(re.search(r"\.card-stars \.star-cap\{font-size:([0-9.]+)px\}", css).group(1))
        overflow_px = (lowest - (box[1] + box[3])) / box[3] * 1.5 * card_px
        # The cap sits on the card's bottom line, so the room under it is the card's own bottom padding
        # (the tighter one on the short cards beside the comments counts).
        bottoms = [float(re.search(rule + r"\{padding:[0-9.]+px [0-9.]+px ([0-9.]+)px\}", css).group(1))
                   for rule in (r"\n\.card-body", r"\.gcard\.compact \.card-body")]
        room_px = min(bottoms)
        self.assertGreaterEqual(room_px, overflow_px, f"the gold tassel hangs {overflow_px:.1f}px below the cap; the card leaves {room_px}px")

    def test_the_cap_is_tossed_once_when_starred_and_keeps_still_for_reduced_motion(self):
        # Starring a game tosses the cap: it jumps, turns once and lands face up. Teachers who ask their
        # device for less motion see no toss at all.
        import re
        css = (PORTAL / "app/static/revival/styles.css").read_text()
        js = (PORTAL / "app/static/revival/app.js").read_text()
        toss = re.search(r"\.star-toggle\.pop \.star-cap\{animation:cap-toss ([0-9.]+)s", css)
        self.assertIsNotNone(toss, "starring a game tosses the cap")
        keyframes = css[css.index("@keyframes cap-toss"):]
        keyframes = keyframes[:keyframes.index("}}") + 2]
        self.assertRegex(keyframes, r"100%\{transform:rotate\(360deg\)\}\}$", "one full turn, landing face up")
        reduced = css[css.index("@media(prefers-reduced-motion:reduce){.star-cap"):]
        self.assertIn(".star-toggle.pop .star-cap", reduced[:reduced.index("}}")], "no toss for reduced motion")
        celebrate = js[js.index("function celebrateStar("):js.index("function commentItem(")]
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)').matches)return", celebrate)
        held = int(re.search(r"button\.classList\.remove\('pop'\);burst\.remove\(\);\},(\d+)\)", celebrate).group(1))
        self.assertGreaterEqual(held, float(toss.group(1)) * 1000, "the toss is never cut short")
        self.assertIn("if(!was&&now&&now.starred)celebrateStar(", js, "only a new star tosses the cap, not removing one")
        self.assertNotIn("star-long", css + js, "the old long star is gone")

    # --- comments ----------------------------------------------------------
    def test_signed_out_visitors_cannot_comment_and_new_comments_wait_for_a_check(self):
        game = self.fx.create_game(title="Comments queue")
        refused = self.comment(self.fx.anon, game, "Lovely game for our class.")
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(refused.get_json()["error"], "Sign in to comment.")
        studio = self.listing(game, self.browser())
        self.assertEqual((studio["viewer"]["can_comment"], studio["viewer"]["reason"]), (False, "signed_out"))
        teacher = self.teacher("commentteacher")
        posted = self.comment(teacher, game, "Loved it in Year 3.\nThe second round was the best.")
        self.assertEqual(posted.status_code, 201, posted.get_json())
        self.assertEqual(posted.get_json()["status"], "pending")
        comment_id = posted.get_json()["id"]
        self.assertEqual(self.listing(game), {"total": 0, "page": 1, "pages": 1, "comments": []})
        mine = self.listing(game, teacher)["viewer"]
        self.assertEqual(len(mine["pending"]), 1)
        self.assertEqual((mine["pending"][0]["status"], mine["pending"][0]["mine"]), ("pending", True))
        self.assertEqual(self.listing(game, self.teacher("otherteacher"))["viewer"]["pending"], [])
        self.assertEqual(self.fx.post(teacher, f"/admin/feedback/comments/{comment_id}", {"action": "approve"}).status_code, 403)
        self.assertEqual(self.moderate_comment(comment_id, "approve").status_code, 302)
        public = self.listing(game)
        self.assertEqual(public["total"], 1)
        shown = public["comments"][0]
        self.assertEqual(shown["text"], "Loved it in Year 3.\nThe second round was the best.")
        self.assertEqual((shown["username"], shown["is_creator"], shown["mine"]), ("commentteacher", False, False))
        self.assertEqual(set(shown), {"id", "text", "lang", "date", "status", "display_name", "username",
                                      "profile_url", "avatar_url", "is_creator", "mine"})
        self.assertNotIn("viewer", public)
        own = self.comment(self.fx.owner, game, "Thank you! More levels soon.").get_json()
        self.assertEqual(self.moderate_comment(own["id"], "approve").status_code, 302)
        creator = next(item for item in self.listing(game)["comments"] if item["id"] == own["id"])
        self.assertTrue(creator["is_creator"])
        staff = self.comment(self.moderator(), game, "Welcome, everyone.").get_json()
        self.assertEqual(staff["status"], "visible")

    def test_contact_details_and_links_are_refused_but_ordinary_text_is_kept(self):
        game = self.fx.create_game(title="Comments checks")
        teacher = self.teacher("checkteacher")
        refused = (
            ("See www.example.com for more", LINKS), ("Try https://example.test/game", LINKS),
            ("visit example dot com today", LINKS), ("go to example[.]tw", LINKS), ("Find it on games.io", LINKS),
            ("Email me at a.teacher@example.com", CONTACT), ("Mail a.teacher＠example.com", CONTACT),
            ("Call 0912-345-678 after school", CONTACT), ("Phone +886 2 2345 6789", CONTACT),
            ("LINE ID: teacher123", CONTACT), ("WeChat: lin_teacher", CONTACT),
            ("a", "Write a little more before posting."), ("x" * 1001, "A comment can be 1,000 characters or fewer."),
        )
        for body, message in refused:
            response = self.comment(teacher, game, body)
            self.assertEqual(response.status_code, 400, body)
            self.assertEqual(response.get_json()["error"], message, body)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_comments"), 0)
        kept = (
            "We used it in the 2025-2026 school year with 28 pupils.",
            "Mr. Lee's class scored 100 200 300 in three rounds.",
            "很好玩！學生（三年級）都很喜歡：特別是第二關。",
            "Clear rules. Our board is 75 inches, the text was easy to read.",
        )
        for body in kept:
            response = self.comment(teacher, game, body)
            self.assertEqual(response.status_code, 201, (body, response.get_json()))
        cleaned = self.comment(teacher, game, "Line one\x00​\n\n\n\n  Line   two  ")
        self.assertEqual(cleaned.status_code, 201)
        with self.fx.db() as db:
            stored = [row[0] for row in db.execute("SELECT body FROM game_comments ORDER BY id")]
        self.assertEqual(stored[:len(kept)], list(kept))
        self.assertEqual(stored[-1], "Line one\n\nLine two")

    def test_three_account_reports_send_a_comment_back_and_approval_clears_them(self):
        game = self.fx.create_game(title="Comments reports")
        teacher = self.teacher("reportedteacher")
        comment_id = self.comment(teacher, game, "Pupils loved the space theme.").get_json()["id"]
        url = f"/api/community/comments/{comment_id}/report"
        self.assertEqual(self.fx.post(self.browser(), url, {"reason": "unkind"}).status_code, 404, "pending comments cannot be reported")
        self.assertEqual(self.moderate_comment(comment_id, "approve").status_code, 302)
        first = self.browser()
        self.assertEqual(self.fx.post(first, url, {"reason": "shouting"}).status_code, 400)
        self.assertEqual(self.fx.post(first, url, {"reason": "unkind"}).status_code, 200)
        repeat = self.fx.post(first, url, {"reason": "spam"})
        self.assertEqual((repeat.status_code, repeat.get_json().get("already")), (200, True))
        # Anonymous reports are counted for moderators but cannot hide a comment,
        # however many browsers send them.
        for _ in range(4):
            self.assertEqual(self.fx.post(self.browser(), url, {"reason": "personal"}).status_code, 200)
        self.assertEqual(self.listing(game)["total"], 1)
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT report_count FROM game_comments WHERE id=?", (comment_id,))["report_count"], 5)
        for number in range(1, 3):
            self.assertEqual(self.fx.post(self.teacher(f"reporterteacher{number}"), url, {"reason": "other"}).status_code, 200)
        self.assertEqual(self.listing(game)["total"], 1, "two account reports are not yet enough")
        self.assertEqual(self.fx.post(self.teacher("reporterteacher3"), url, {"reason": "other"}).status_code, 200)
        self.assertEqual(self.listing(game)["total"], 0)
        with self.fx.db() as db:
            row = self.fx.fetchone(db, "SELECT status, held_reason, report_count FROM game_comments WHERE id=?", (comment_id,))
        self.assertEqual((row["status"], row["held_reason"], row["report_count"]), ("pending", "reported", 8))
        page = self.moderator().get("/admin/feedback").get_data(as_text=True)
        self.assertIn("Pupils loved the space theme.", page)
        # The owner wanted the moderators' buttons "less balloony and more functional" (6 Nov 2026):
        # small square-cornered buttons side by side, coloured by what they do.
        actions = page[page.index('<div class="mod-actions">'):]
        actions = actions[:actions.index("</td>")]
        for kind in ('mod-btn mod-approve', '"mod-btn"', 'mod-btn mod-delete'):
            self.assertIn(kind, actions)
        self.assertNotIn("btn-secondary btn-sm", page, "no pill buttons on the moderators' page")
        css = (PORTAL / "app/static/revival/styles.css").read_text()
        self.assertRegex(css, r"\.mod-btn\{[^}]*min-height:32px[^}]*border-radius:8px")
        self.assertRegex(css, r"\.mod-actions\{[^}]*flex-wrap:nowrap", "the buttons stay side by side")
        self.assertEqual(self.moderate_comment(comment_id, "approve").status_code, 302)
        self.assertEqual(self.listing(game)["total"], 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_comment_reports WHERE comment_id=?", (comment_id,)), 0)
        self.assertEqual(self.moderate_comment(comment_id, "hide").status_code, 302)
        self.assertEqual(self.listing(game)["total"], 0)
        self.assertEqual(self.moderate_comment(comment_id, "delete").status_code, 302)
        self.assertEqual(self.moderate_comment(comment_id, "delete").status_code, 404)

    def test_authors_delete_only_their_own_comments(self):
        game = self.fx.create_game(title="Comments delete")
        author = self.teacher("authorteacher")
        comment_id = self.comment(author, game, "Worked well with two teams.").get_json()["id"]
        url = f"/api/community/comments/{comment_id}/delete"
        self.assertEqual(self.fx.post(self.fx.anon, url).status_code, 401)
        self.assertEqual(self.fx.post(self.teacher("strangerteacher"), url).status_code, 404)
        self.assertEqual(self.fx.post(author, url).status_code, 200)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_comments"), 0)

    def test_trusted_mode_skips_the_queue_only_for_proven_accounts(self):
        from app import config

        game = self.fx.create_game(title="Comments trusted")
        teacher = self.teacher("trustedteacher")
        with mock.patch.object(config, "COMMENT_MODERATION", "trusted"):
            for number in range(3):
                posted = self.comment(teacher, game, f"Round {number} went well.").get_json()
                self.assertEqual(posted["status"], "pending")
                self.assertEqual(self.moderate_comment(posted["id"], "approve").status_code, 302)
            self.assertEqual(self.comment(teacher, game, "Fourth round went well.").get_json()["status"], "visible")
            other = self.teacher("hiddenteacher")
            ids = [self.comment(other, game, f"Note {number} from class.").get_json()["id"] for number in range(4)]
            for comment_id in ids[:3]:
                self.moderate_comment(comment_id, "approve")
            self.moderate_comment(ids[3], "hide")
            self.assertEqual(self.comment(other, game, "One more note.").get_json()["status"], "pending")
        self.assertEqual(self.comment(teacher, game, "Back to the queue in pre mode.").get_json()["status"], "pending")

    def test_one_account_can_post_only_so_many_comments_an_hour(self):
        from app.services import comments

        game = self.fx.create_game(title="Comments limit")
        limited = self.teacher("busyteacher")
        with mock.patch.object(comments, "CREATE_LIMIT", 4):
            codes = [self.comment(limited, game, f"Comment number {number} here.").status_code for number in range(4)]
        self.assertEqual(codes, [201, 201, 201, 429])
        self.assertEqual(self.comment(limited, game, "x").status_code, 400, "checks still run before the limit")

    def test_feedback_follows_the_game_id_and_leaves_with_the_game(self):
        game = self.fx.create_game(title="Comments follow game")
        teacher = self.teacher("followteacher")
        comment_id = self.comment(teacher, game, "Great warm-up activity.").get_json()["id"]
        self.moderate_comment(comment_id, "approve")
        self.fx.post(self.browser(), f"/api/community/comments/{comment_id}/report", {"reason": "other"})
        visitor = self.browser()
        self.play(visitor, game)
        self.assertEqual(self.star(visitor, game).status_code, 200)
        with self.fx.db() as db:
            category = db.execute("SELECT id FROM categories ORDER BY id DESC LIMIT 1").fetchone()[0]
            db.execute("DELETE FROM game_categories WHERE game_id=?", (game["id"],))
            db.execute("INSERT INTO game_categories(game_id, category_id) VALUES (?,?)", (game["id"], category))
        self.assertEqual(self.listing(game)["total"], 1)
        self.assertEqual(self.public_stars(game), {"count": 1})
        with self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/delete", {"confirm_title": game["title"]}) as response:
            self.assertEqual(response.status_code, 302)
        for table, column in (("game_stars", "game_id"), ("game_star_totals", "game_id"), ("game_comments", "game_id")):
            self.assertEqual(self.count(f"SELECT COUNT(*) FROM {table} WHERE {column}=?", (game["id"],)), 0, table)
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_comment_reports WHERE comment_id=?", (comment_id,)), 0)

    def test_comment_text_is_returned_as_text_and_escaped_on_the_admin_page(self):
        game = self.fx.create_game(title="Comments escaping")
        teacher = self.teacher("escapeteacher")
        body = "<script>alert(1)</script> nice game & clear rules"
        comment_id = self.comment(teacher, game, body).get_json()["id"]
        page = self.moderator().get("/admin/feedback").get_data(as_text=True)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; nice game &amp; clear rules", page)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.moderate_comment(comment_id, "approve")
        self.assertEqual(self.listing(game)["comments"][0]["text"], body)

    # --- regressions from the independent review (5 Nov 2026) ----------------
    def test_dropping_the_rater_cookie_does_not_add_stars(self):
        game = self.fx.create_game(title="Review stuffing")
        attacker = self.browser()
        self.play(attacker, game)
        for _ in range(5):
            self.assertEqual(self.star(attacker, game).status_code, 200)
            attacker.delete_cookie("cbg_rater", path="/")
        self.assertEqual(self.public_stars(game), {"count": 1})
        stranger = self.browser()  # a fresh session that never opened the game
        self.assertEqual(self.star(stranger, game).status_code, 403)
        self.assertEqual(self.public_stars(game), {"count": 1})

    def test_a_double_tap_in_one_session_is_one_star(self):
        game = self.fx.create_game(title="Review double tap")
        first = self.browser()
        self.play(first, game)
        token = self.fx.csrf(first)
        name = self.fx.app.config["SESSION_COOKIE_NAME"]
        second = self.browser()  # the same browser's second request, before any cookie came back
        second.set_cookie(name, first.get_cookie(name).value)
        one = first.post(f"/api/community/game/{game['slug']}/stars", data={"csrf_token": token})
        two = second.post(f"/api/community/game/{game['slug']}/stars", data={"csrf_token": token})
        self.assertEqual((one.status_code, two.status_code), (200, 200))
        self.assertEqual(self.public_stars(game), {"count": 1})
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_stars WHERE game_id=?", (game["id"],)), 1)

    def test_a_hidden_star_can_be_neither_removed_nor_revived(self):
        game = self.fx.create_game(title="Review hidden")
        visitors = []
        for _ in range(3):
            visitor = self.browser()
            self.play(visitor, game)
            self.assertEqual(self.star(visitor, game).status_code, 200)
            visitors.append(visitor)
        url = f"/admin/feedback/stars/{game['id']}"
        self.assertEqual(self.fx.post(self.moderator(), url, {"action": "hide_visitor_votes"}).status_code, 302)
        viewer = self.studio_stars(visitors[0], game)["viewer"]
        self.assertEqual((viewer["starred"], viewer["held"]), (True, True))
        for visitor in visitors:
            removed = self.unstar(visitor, game)
            self.assertEqual(removed.status_code, 200)
            self.assertEqual((removed.get_json()["count"], removed.get_json()["viewer"]["held"]), (0, True),
                             "a hidden star stays hidden and the reply says so")
            self.assertEqual(self.star(visitor, game).status_code, 200)
        self.assertEqual(self.public_stars(game), {"count": 0})
        self.assertEqual(self.count("SELECT COUNT(*) FROM game_stars WHERE game_id=? AND status='hidden'", (game["id"],)), 3)

    def test_rollback_export_reads_rows_through_the_mariadb_wrapper(self):
        from sqlalchemy import create_engine
        import app.db as appdb

        game = self.fx.create_game(title="Review rollback wrapper")
        visitor = self.browser()
        self.play(visitor, game)
        self.assertEqual(self.star(visitor, game).status_code, 200)
        script = self.load_rollback_script()
        engine = create_engine("sqlite:///" + os.environ["DATABASE_PATH"])
        wrapper = appdb.SQLAlchemyConnection(engine.connect())  # the class app.db.connect() returns for MariaDB
        try:
            rows = script._rows(wrapper, "game_stars")
        finally:
            wrapper.close()
            engine.dispose()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["voter_kind"], rows[0]["status"]), ("visitor", "active"))
        json.dumps(rows, default=str)

    def test_a_failed_drop_leaves_a_ledger_that_rebuilds_the_tables(self):
        script = self.load_rollback_script()
        database = os.environ["DATABASE_PATH"]
        real_connect = script._connect

        class FailingSecondDrop:
            def __init__(self, inner):
                self.inner, self.drops = inner, 0

            def execute(self, sql, *args):
                if sql.startswith("DROP TABLE"):
                    self.drops += 1
                    if self.drops == 2:
                        raise RuntimeError("simulated failure part-way through the drops")
                return self.inner.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(self.inner, name)

        with mock.patch.object(script, "_connect", lambda path: FailingSecondDrop(real_connect(path))):
            with self.assertRaises(RuntimeError):
                script.main(["--sqlite", database, "--drop", "--confirm", "drop stars and comments"])
        with self.fx.db() as db:
            self.assertIsNone(db.execute("SELECT version FROM schema_migrations WHERE version=18").fetchone())
            from app.migrations import FEEDBACK_TABLES, run_migrations
            self.assertEqual(run_migrations(db), [18])
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue(set(FEEDBACK_TABLES) <= names)

    def test_a_hidden_comment_cannot_be_deleted_to_regain_trust(self):
        from app import config

        game = self.fx.create_game(title="Review trusted")
        teacher = self.teacher("sneakyteacher")
        with mock.patch.object(config, "COMMENT_MODERATION", "trusted"):
            ids = [self.comment(teacher, game, f"Note {number} from class.").get_json()["id"] for number in range(4)]
            for comment_id in ids[:3]:
                self.moderate_comment(comment_id, "approve")
            self.moderate_comment(ids[3], "hide")
            self.assertEqual(self.fx.post(teacher, f"/api/community/comments/{ids[3]}/delete").status_code, 404)
            self.assertEqual(self.comment(teacher, game, "Straight onto the page?").get_json()["status"], "pending")
        self.assertEqual(self.fx.post(teacher, f"/api/community/comments/{ids[0]}/delete").status_code, 200)

    def test_ordinary_text_is_not_mistaken_for_links_or_phone_numbers(self):
        from app.services.comments import CommentError, clean_body

        for text in ("Great game.My class loved it.", "Es muy divertido.Es perfecto para mi clase.",
                     "Year 3.Me and my co-teacher used it twice.", "Final scores 160 140 120 80, very close!",
                     "Quick warm-up // pupils loved it", "We used it on the 05 06 07 08 09 dates",
                     "Scores 0 10 20 30 40 50", "Round 2.Co-op mode was the favourite."):
            try:
                clean_body(text)
            except CommentError as error:
                self.fail(f"{text!r} was refused: {error}")
        for text, message in (("see abc.my/page", LINKS), ("//example.com/x", LINKS), ("call 138-1234-5678", CONTACT),
                              ("(02) 2345 6789", CONTACT), ("+1 (555) 123-4567", CONTACT)):
            with self.assertRaises(CommentError, msg=text) as caught:
                clean_body(text)
            self.assertEqual(str(caught.exception), message, text)

    def test_simultaneous_reports_from_one_account_count_once(self):
        game = self.fx.create_game(title="Review report race")
        author = self.teacher("raceauthor")
        comment_id = self.comment(author, game, "Lovely game for revision.").get_json()["id"]
        self.moderate_comment(comment_id, "approve")
        self.add_teacher("racereporter")
        for _ in range(4):
            clients = [self.fx.login("racereporter") for _ in range(2)]
            tokens = [self.fx.csrf(client) for client in clients]
            with self.fx.db() as db:
                db.execute("DELETE FROM game_comment_reports WHERE comment_id=?", (comment_id,))
                db.execute("UPDATE game_comments SET status='visible', report_count=0 WHERE id=?", (comment_id,))
            ready = threading.Barrier(2)

            def send(index):
                ready.wait(timeout=10)
                with clients[index].post(f"/api/community/comments/{comment_id}/report",
                                         data={"csrf_token": tokens[index], "reason": "spam"}) as response:
                    return response.status_code

            with ThreadPoolExecutor(max_workers=2) as executor:
                self.assertEqual(sorted(executor.map(send, range(2))), [200, 200])
            self.assertEqual(self.count("SELECT COUNT(*) FROM game_comment_reports WHERE comment_id=?", (comment_id,)), 1)

    def test_a_mariadb_deadlock_is_retried_once(self):
        from app.db import is_deadlock_error
        from app.services import stars

        class Driver(Exception):
            pass

        class Wrapped(Exception):
            def __init__(self, code):
                super().__init__("wrapped")
                self.orig = Driver(code, "Deadlock found when trying to get lock")

        self.assertTrue(is_deadlock_error(Wrapped(1213)))
        self.assertFalse(is_deadlock_error(Wrapped(1062)))
        self.assertFalse(is_deadlock_error(ValueError("plain")))
        game = self.fx.create_game(title="Review deadlock")
        visitor = self.browser()
        self.play(visitor, game)
        real_star, calls = stars.star, []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise Wrapped(1213)
            return real_star(*args, **kwargs)

        with mock.patch.object(stars, "star", flaky):
            response = self.star(visitor, game)
        self.assertEqual((response.status_code, len(calls)), (200, 2))
        self.assertEqual(self.public_stars(game), {"count": 1})

    def test_the_session_stays_small_after_many_plays(self):
        games = [self.fx.create_game(title=f"Review size {number}") for number in range(61)]
        visitor = self.browser()
        for game in games:
            self.play(visitor, game)
        name = self.fx.app.config["SESSION_COOKIE_NAME"]
        self.assertLess(len(visitor.get_cookie(name).value), 1200)

    def test_comment_checks_stay_fast_on_hostile_input(self):
        import time
        from app.services.comments import CommentError, clean_body

        hostile = ("a" * 1000, "a@" * 500, "a" * 400 + "@" + "b" * 599, "x." * 500, "1 " * 500, "0" + " 1" * 499,
                   "www" * 333, "line " * 200, "ab-" * 333, "@" * 1000, "\n" * 1000 + "ok", "１" * 1000)
        for text in hostile:
            started = time.perf_counter()
            try:
                clean_body(text)
            except CommentError:
                pass
            self.assertLess(time.perf_counter() - started, 0.05, text[:20])

    def test_privacy_page_describes_stars_accurately_in_every_language(self):
        retired = ("A star rating stores the number of stars and a keyed hash of either a random rating cookie",
                   "A visitor's star rating is stored with a keyed hash of a random rating cookie",
                   "A visitor's star is stored with a keyed hash of a random cookie")
        current = ("A visitor's merit is stored with a keyed hash of a random cookie; "
                   "a signed-in teacher's merit is stored with their account.")
        for lang in LOCALES:
            catalog = json.loads((PORTAL / "app/static/revival/locales" / f"{lang}.json").read_text())
            self.assertFalse(any(key.startswith(retired) for key in catalog), lang)
            key = next(key for key in catalog if key.startswith(current))
            self.assertTrue(catalog[key].strip(), lang)
        page = self.fx.anon.get("/privacy?lang=zh-TW").get_data(as_text=True)
        self.assertIn("嘉獎與留言", page)
        self.assertIn("已登入教師給的嘉獎會與其帳號一起儲存", page)
        self.assertIn("審核人員可以隱藏留言或嘉獎", page)
        english = self.fx.anon.get("/privacy?lang=en").get_data(as_text=True)
        self.assertIn("Merits and comments", english)
        self.assertIn("a signed-in teacher&#39;s merit is stored with their account", english)
        self.assertNotIn("rating cookie", english)

    # --- interface text ----------------------------------------------------
    def test_new_interface_text_exists_in_all_ten_languages(self):
        catalogs = {lang: json.loads((PORTAL / "app/static/revival/locales" / f"{lang}.json").read_text()) for lang in LOCALES}
        for key in INTERFACE_KEYS:
            names = set(re.findall(r"\{(\w+)\}", key))
            for lang in LOCALES:
                self.assertIn(key, catalogs[lang], (lang, key))
                value = catalogs[lang][key]
                for text in (value.values() if isinstance(value, dict) else [value]):
                    self.assertTrue(text.strip(), (lang, key))
                    self.assertEqual(set(re.findall(r"\{(\w+)\}", text)), names, (lang, key))
        self.assertEqual(set(catalogs["ru"]["{count} merits"]), {"one", "few", "many", "other"})
        self.assertEqual(set(catalogs["en"]["{count} merits"]), {"one", "other"})
        # The count is open-ended (13 merits, 250 merits): the Japanese つ counter only works up to 9.
        self.assertNotIn("つ", json.dumps(catalogs["ja"]["{count} merits"], ensure_ascii=False))
        self.assertEqual(catalogs["ko"]["Thanks! Your comment will show after a quick check."], "감사합니다! 댓글은 간단한 확인 후 표시됩니다.")
        self.assertNotIn(" AI", " ".join(str(catalogs["en"][key]) for key in INTERFACE_KEYS))
        script = (PORTAL / "app/static/revival/app.js").read_text()
        bundle = (PORTAL / "app/static/revival/i18n-complete.js").read_text()
        for key in INTERFACE_KEYS[:7]:
            self.assertIn(json.dumps(key, ensure_ascii=False), bundle)
        for key in RETIRED_KEYS:
            for lang in LOCALES:
                self.assertNotIn(key, catalogs[lang], (lang, key))
            self.assertNotIn(json.dumps(key, ensure_ascii=False), bundle)
            self.assertNotIn(f"'{key}'", script)
        servers = {lang: json.loads((PORTAL / "app/static/i18n" / f"{lang}.json").read_text())["messages"] for lang in LOCALES}
        for key in SERVER_KEYS:
            for lang in LOCALES:
                self.assertIn(key, servers[lang], (lang, key))
                self.assertTrue(servers[lang][key]["value"].strip(), (lang, key))
        for lang in LOCALES:
            self.assertNotIn("admin.feedback.average", servers[lang], lang)
        self.assertEqual(servers["en"]["admin.feedback.starsHeading"]["value"], "Merits")
        # The owner renamed stars to merits (6 Nov 2026): no language may still say "star" for them,
        # on the game page, the privacy page or the moderators' page. The pattern catches every
        # language's old star wording (게임별 "per game" is not 별 "star").
        star_words = re.compile(r"(?i)\bstars?\b|星|estrella|звезд|звёзд|ดาว|bintang|\bsao\b|(?<![가-힣])별|スター")
        merit_keys = [key for key in INTERFACE_KEYS if "merit" in key.lower()]
        self.assertEqual(len(merit_keys), 7)
        for lang in LOCALES:
            merit_keys_here = merit_keys + [key for key in catalogs[lang] if key.startswith("A visitor's merit")]
            for key in merit_keys_here:
                for text in (catalogs[lang][key].values() if isinstance(catalogs[lang][key], dict) else [catalogs[lang][key]]):
                    self.assertNotRegex(text, star_words, (lang, key))
            for key in ("admin.nav.feedback", "admin.feedback.heading", "admin.feedback.lede", "admin.feedback.starsHeading",
                        "admin.feedback.starsLede", "admin.feedback.votes", "admin.feedback.visitorVotes",
                        "admin.feedback.hiddenVotes", "admin.feedback.hideVisitors", "admin.feedback.restoreVotes",
                        "admin.feedback.noVotes"):
                self.assertNotRegex(servers[lang][key]["value"], star_words, (lang, key))
        for key in ("Give this game a merit", "Take back your merit", "Report comment", "Post comment", "{count} / {max}", "Show more comments"):
            self.assertIn(key, script)
        for gone in ("star-vote", "star-remove", "starAfterPlay", "out of 5",
                     # The teacher recommendation panel, its dialog and the card line are gone (6 Nov 2026).
                     "ratingPanel", "open-rating", "rating-dialog", "teachers recommend", "owner_view",
                     # One long star replaced the row of stars the same day.
                     "starPile", "star-3d"):
            self.assertNotIn(gone, script)
        self.assertNotIn(".rating-", (PORTAL / "app/static/revival/styles.css").read_text())


if __name__ == "__main__":
    unittest.main()
