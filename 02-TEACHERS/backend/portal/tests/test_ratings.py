"""Teacher ratings: recommend, checked comments, and migration 15.

Synthetic teachers only. Nothing here touches a real database.
"""
import json
from concurrent.futures import ThreadPoolExecutor
import re
import sqlite3
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
DASH = "\u2013"
RATING_KEYS = (
    "What teachers said",
    "Be one of the first teachers to rate it.",
    "{pos} of {n} teachers recommend it",
    "Most often used with ages {age}",
    "Most often used with adults",
    "Sign in to rate this game",
    "Sign in to rate this game.",
    "Play it first, then tell other teachers how it went.",
    "Teachers will rate your game here",
    "Teachers will rate your game here.",
    "This game is not available.",
    "Rate this game",
    "You played this. How did it go?",
    "Edit your rating",
    "Would you recommend this game to another teacher?",
    "\U0001f44d Yes",
    "\U0001f44e Not yet",
    "Went well",
    "Could be better",
    "Which ages did you use it with?",
    "A short comment for other teachers",
    "Please don't include pupils' names.",
    "Save rating",
    "Remove my rating",
    "Thanks! Your comment will appear after a quick check.",
    "Your rating is saved.",
    "\U0001f44d {count} teachers recommend",
    "Most recommended",
    "{count} ratings · {recommend} recommend",
    "No teacher ratings yet",
    "\U0001f600 Pupils loved it",
    "\U0001f5a5\ufe0f Easy to run on the board",
    "\U0001f4cf Clear rules",
    "\U0001f465 Great for teams",
    "\U0001f501 Good for revision",
    "\U0001f50d Text too small on the projector",
    "\U0001f9d7 Too hard for my class",
    "\U0001f4a4 Too easy",
    "\u2753 Instructions unclear",
    "\U0001f41e Something didn't work",
    f"3{DASH}5", f"5{DASH}7", f"7{DASH}9", f"9{DASH}11", f"11{DASH}14", f"14{DASH}18",
    "Adults",
    'How did "{title}" go in your class?',
    "{count} / 300",
    "Check the rating and try again.",
    "A comment can be 300 characters or fewer.",
    "Too many ratings. Please wait and try again.",
    "This rating was not found.",
)


class TeacherRatingTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.clients = {}

    def teacher(self, username):
        if username not in self.clients:
            now = "2026-10-07T00:00:00Z"
            with self.fx.db() as db:
                hashed = self.fx.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (self.fx.ids["creator"],))["password_hash"]
                self.fx.execute(db, """INSERT INTO users
                    (username,email,password_hash,display_name,role,status,email_verified_at,
                     auth_version,created_at,updated_at)
                    VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                    (username, f"{username}@example.test", hashed, username, now, now, now))
            self.clients[username] = self.fx.login(username)
        return self.clients[username]

    def play(self, client, game):
        response = client.get(f"/games/{game['slug']}/play")
        self.assertEqual(response.status_code, 200)
        return response

    def rate(self, client, game, **fields):
        data = {"recommend": fields.pop("recommend", "1"), **fields}
        return self.fx.post(client, f"/api/community/game/{game['slug']}/rating", data)

    # Pages no longer show or receive teacher recommendations (6 Nov 2026). The stored rows, the save
    # route and the admin page remain, so their summary is read through the service directly.
    def summary(self, game, client=None, public=True):
        from app.services import ratings
        with self.fx.app.test_request_context(), self.fx.db() as db:
            row = self.fx.fetchone(db, "SELECT * FROM games WHERE id=?", (game["id"],))
            viewer = None
            if not public:
                self.assertIs(client, self.fx.owner, "only the creator's own view is read here")
                viewer = self.fx.fetchone(db, "SELECT * FROM users WHERE id=?", (self.fx.ids["creator"],))
            return ratings.summary(db, row, viewer=viewer, public_only=public)

    def card(self, game):
        from app.services import ratings
        with self.fx.db() as db:
            return ratings.card_ratings(db, [game["id"]])[game["id"]]

    def assert_hidden_numbers(self, payload):
        self.assertEqual(payload["state"], "new")
        self.assertNotIn("count", payload)
        self.assertNotIn("recommend_count", payload)
        self.assertNotIn("top_age_band", payload)
        self.assertNotIn("comments", payload)
        for tag in payload.get("tags") or []:
            self.assertIsInstance(tag, str)

    def test_migration_creates_four_tables_and_a_second_run_keeps_rows(self):
        from app.migrations import _m015_teacher_ratings

        connection = sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
        connection.execute("INSERT INTO users(email) VALUES ('teacher1@example.test')")
        before = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        _m015_teacher_ratings(connection)
        _m015_teacher_ratings(connection)
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"game_plays", "game_ratings", "game_rating_tags", "game_rating_totals"} <= names)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0], before)
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(game_ratings)")}
        self.assertIn("idx_rating_game_status", indexes)
        self.assertIn("idx_rating_comment_updated", indexes)

        with self.fx.db() as db:
            users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            games = db.execute("SELECT COUNT(*) FROM games").fetchone()[0]
            _m015_teacher_ratings(db)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users").fetchone()[0], users)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0], games)
            live = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"game_plays", "game_ratings", "game_rating_tags", "game_rating_totals"} <= live)

    def test_signed_out_summary_has_no_viewer_and_post_is_rejected(self):
        game = self.fx.create_game(title="Recommend Sample Public")
        draft = self.fx.create_game(title="Recommend Sample Draft", action="draft")
        body = self.summary(game)
        self.assertNotIn("viewer", body)
        self.assertNotIn("owner_view", body)
        self.assert_hidden_numbers(body)
        refused = self.fx.post(self.fx.anon, f"/api/community/game/{game['slug']}/rating", {"recommend": "1"})
        self.assertEqual(refused.status_code, 401)
        self.assertEqual(refused.get_json()["reason"], "signed_out")
        self.assertEqual(self.fx.anon.get(f"/api/library/game/{draft['slug']}/ratings").status_code, 404)

    def test_creator_and_teacher_who_has_not_played_cannot_rate(self):
        game = self.fx.create_game(title="Recommend Sample Owned")
        draft = self.fx.create_game(title="Recommend Sample Hidden", action="draft")
        teacher = self.teacher("teacher1")
        owner = self.fx.post(self.fx.owner, f"/api/community/game/{game['slug']}/rating", {"recommend": "1"})
        self.assertEqual(owner.status_code, 403)
        self.assertEqual(owner.get_json()["reason"], "own_game")
        studio = self.summary(game, client=self.fx.owner, public=False)
        self.assertEqual(studio["viewer"]["reason"], "own_game")
        self.assertEqual(studio["viewer"]["can_rate"], False)
        self.assertEqual(studio["owner_view"]["count"], 0)
        self.assertNotIn("viewer", self.summary(game, client=self.fx.owner))
        waiting = self.rate(teacher, game)
        self.assertEqual(waiting.status_code, 403)
        self.assertEqual(waiting.get_json()["reason"], "not_played")
        self.assertEqual(self.fx.post(teacher, f"/api/community/game/{draft['slug']}/rating", {"recommend": "1"}).status_code, 404)

    def test_simultaneous_first_ratings_keep_every_teacher_and_exact_totals(self):
        game = self.fx.create_game(title="Concurrent recommendations")
        clients = [self.teacher(f"concurrent{index}") for index in range(6)]
        for client in clients:
            self.play(client, game).close()
        csrf = [self.fx.csrf(client) for client in clients]
        ready = threading.Barrier(len(clients))

        def save(index):
            ready.wait(timeout=10)
            with clients[index].post(f"/api/community/game/{game['slug']}/rating", data={
                "csrf_token": csrf[index], "recommend": str(index % 2), "tags": "clear_rules",
            }) as response:
                return response.status_code

        with ThreadPoolExecutor(max_workers=len(clients)) as executor:
            self.assertEqual(list(executor.map(save, range(len(clients)))), [200] * len(clients))
        with self.fx.db() as db:
            rows = self.fx.fetchone(db, "SELECT COUNT(*) AS n, SUM(recommend) AS yes FROM game_ratings WHERE game_id=?", (game["id"],))
            totals = self.fx.fetchone(db, "SELECT * FROM game_rating_totals WHERE game_id=?", (game["id"],))
            self.assertEqual((rows["n"], rows["yes"]), (6, 3))
            self.assertEqual((totals["rating_count"], totals["recommend_count"]), (6, 3))

    def test_saving_after_play_updates_one_row_and_stores_the_version(self):
        game = self.fx.create_game(title="Recommend Sample Played")
        teacher = self.teacher("teacher1")
        self.play(teacher, game)
        saved = self.rate(teacher, game, tags=["pupils_loved", "pupils_loved", "teams"], age_band="5-7", comment="Clear on the board.")
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual(saved.get_json()["comment_status"], "pending")
        with self.fx.db() as db:
            version_id = self.fx.fetchone(db, "SELECT id FROM game_versions WHERE game_id=?", (game["id"],))["id"]
            row = self.fx.fetchone(db, "SELECT * FROM game_ratings WHERE game_id=?", (game["id"],))
            self.assertEqual(row["version_id"], version_id)
            self.assertIsNone(row["stars"])
            self.assertEqual(row["recommend"], 1)
            tags = [item["tag"] for item in db.execute("SELECT tag FROM game_rating_tags WHERE rating_id=? ORDER BY tag", (row["id"],))]
            self.assertEqual(tags, ["pupils_loved", "teams"])
        again = self.rate(teacher, game, recommend="0", tags=["clear_rules"], age_band="7-9", comment="Clear on the board.")
        self.assertEqual(again.status_code, 200)
        with self.fx.db() as db:
            rows = db.execute("SELECT recommend, comment_status, age_band FROM game_ratings WHERE game_id=?", (game["id"],)).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][0], 0)
            self.assertEqual(rows[0][1], "pending")
            self.assertEqual(rows[0][2], "7-9")
            totals = self.fx.fetchone(db, "SELECT rating_count, recommend_count FROM game_rating_totals WHERE game_id=?", (game["id"],))
            self.assertEqual((totals["rating_count"], totals["recommend_count"]), (1, 0))
        removed = self.fx.post(teacher, f"/api/community/game/{game['slug']}/rating/delete")
        self.assertEqual(removed.status_code, 200)
        missing = self.fx.post(teacher, f"/api/community/game/{game['slug']}/rating/delete")
        self.assertEqual(missing.status_code, 404)
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_ratings WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_rating_tags").fetchone()[0], 0)
            totals = self.fx.fetchone(db, "SELECT rating_count, recommend_count FROM game_rating_totals WHERE game_id=?", (game["id"],))
            self.assertEqual((totals["rating_count"], totals["recommend_count"]), (0, 0))

    def test_counts_stay_hidden_until_three_ratings(self):
        game = self.fx.create_game(title="Recommend Sample Threshold")
        self.assert_hidden_numbers(self.summary(game))
        self.assert_hidden_numbers(self.card(game))
        for number in (1, 2, 3):
            client = self.teacher(f"teacher{number}")
            self.play(client, game)
            saved = self.rate(client, game, tags=["pupils_loved"], age_band="5-7", comment=f"Note {number}")
            self.assertEqual(saved.status_code, 200, saved.get_json())
            body = self.summary(game)
            card = self.card(game)
            if number < 3:
                self.assert_hidden_numbers(body)
                self.assert_hidden_numbers(card)
                self.assertEqual(body["tags"], ["pupils_loved"])
            else:
                self.assertEqual(body["state"], "rated")
                self.assertEqual(body["count"], 3)
                self.assertEqual(body["recommend_count"], 3)
                self.assertEqual(body["top_age_band"], "5-7")
                self.assertEqual(body["tags"], [{"tag": "pupils_loved", "count": 3}])
                self.assertEqual(body["comments"], [])
                self.assertEqual(card, {"state": "rated", "count": 3, "recommend_count": 3})
        studio = self.summary(game, client=self.fx.owner, public=False)
        self.assertEqual(studio["owner_view"]["count"], 3)
        self.assertEqual(studio["owner_view"]["recommend_count"], 3)

    def test_comments_stay_hidden_until_a_moderator_approves(self):
        game = self.fx.create_game(title="Recommend Sample Comments")
        teachers = []
        for number in (1, 2, 3):
            client = self.teacher(f"teacher{number}")
            teachers.append(client)
            self.play(client, game)
            saved = self.rate(client, game, comment="Clear on the board." if number == 1 else "")
            self.assertEqual(saved.status_code, 200, saved.get_json())
        with self.fx.db() as db:
            rating_id = self.fx.fetchone(db, """SELECT id FROM game_ratings
                WHERE game_id=? AND comment<>''""", (game["id"],))["id"]
        self.assertEqual(self.summary(game)["comments"], [])
        teacher = teachers[0]
        self.assertEqual(self.fx.post(teacher, f"/admin/ratings/{rating_id}", {"action": "approve_comment"}).status_code, 403)
        moderator = self.fx.login("moderator")
        self.assertEqual(self.fx.post(moderator, f"/admin/ratings/{rating_id}", {"action": "approve_comment"}).status_code, 302)
        shown = self.summary(game)["comments"]
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0]["text"], "Clear on the board.")
        self.assertEqual(shown[0]["username"], "teacher1")
        self.assertEqual(self.fx.post(moderator, f"/admin/ratings/{rating_id}", {"action": "hide_comment"}).status_code, 302)
        self.assertEqual(self.summary(game)["comments"], [])
        self.assertEqual(self.summary(game)["count"], 3)
        kept = self.rate(teacher, game, comment="Clear on the board.")
        self.assertEqual(kept.get_json()["comment_status"], "hidden")
        changed = self.rate(teacher, game, comment="We played it again.")
        self.assertEqual(changed.get_json()["comment_status"], "pending")
        self.assertEqual(self.summary(game)["comments"], [])
        self.assertEqual(self.fx.post(moderator, f"/admin/ratings/{rating_id}", {"action": "hide_rating"}).status_code, 302)
        self.assert_hidden_numbers(self.summary(game))
        with self.fx.db() as db:
            totals = self.fx.fetchone(db, "SELECT rating_count FROM game_rating_totals WHERE game_id=?", (game["id"],))
            self.assertEqual(totals["rating_count"], 2)
        self.assertEqual(self.fx.post(moderator, f"/admin/ratings/{rating_id}", {"action": "restore_rating"}).status_code, 302)
        self.assertEqual(self.summary(game)["count"], 3)
        self.assertEqual(self.summary(game)["comments"], [])

    def test_unknown_input_is_rejected_and_control_characters_are_removed(self):
        game = self.fx.create_game(title="Recommend Sample Checks")
        teacher = self.teacher("teacher1")
        self.play(teacher, game)
        unknown_tag = self.rate(teacher, game, tags=["not_a_tag"])
        self.assertEqual(unknown_tag.status_code, 400)
        self.assertEqual(unknown_tag.get_json()["error"], "Check the rating and try again.")
        unknown_age = self.rate(teacher, game, age_band="99")
        self.assertEqual(unknown_age.status_code, 400)
        too_long = self.rate(teacher, game, comment="a" * 301)
        self.assertEqual(too_long.status_code, 400)
        self.assertEqual(too_long.get_json()["error"], "A comment can be 300 characters or fewer.")
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_ratings WHERE game_id=?", (game["id"],)).fetchone()[0], 0)
        cleaned = self.rate(teacher, game, comment="Hello\x00there\nworld")
        self.assertEqual(cleaned.status_code, 200, cleaned.get_json())
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db, "SELECT comment FROM game_ratings WHERE game_id=?", (game["id"],))["comment"], "Hellothereworld")

    def test_stored_recommendations_no_longer_order_or_reach_the_catalogue(self):
        from app.services.ratings import recompute_totals, wilson_lower_bound

        self.assertGreater(wilson_lower_bound(2, 2), wilson_lower_bound(3, 10))
        self.assertGreater(wilson_lower_bound(46, 50), wilson_lower_bound(3, 3))
        specs = (
            ("Recommend Sample High", "2026-01-01T00:00:00Z", 46, 4),
            ("Recommend Sample Mid", "2026-01-02T00:00:00Z", 3, 0),
            ("Recommend Sample Thin", "2026-01-03T00:00:00Z", 3, 7),
            ("Recommend Sample Fresh", "2026-03-01T00:00:00Z", 0, 0),
            ("Recommend Sample Pair", "2026-04-01T00:00:00Z", 2, 0),
        )
        games = {title: self.fx.create_game(title=title) for title, *_rest in specs}
        now = "2026-10-07T00:00:00Z"
        with self.fx.db() as db:
            hashed = self.fx.fetchone(db, "SELECT password_hash FROM users WHERE id=?", (self.fx.ids["creator"],))["password_hash"]
            user_ids = []
            for number in range(1, 51):
                name = f"rater{number:02d}"
                cursor = self.fx.execute(db, """INSERT INTO users
                    (username,email,password_hash,display_name,role,status,email_verified_at,
                     auth_version,created_at,updated_at)
                    VALUES (?,?,?,?, 'teacher','active',?,1,?,?)""",
                    (name, f"{name}@example.test", hashed, f"Sample Rater {number}", now, now, now))
                user_ids.append(cursor.lastrowid)
            # Opens disagree with both the publish order and the old recommendation order.
            opens = {"Recommend Sample High": 0, "Recommend Sample Mid": 5, "Recommend Sample Thin": 1,
                     "Recommend Sample Fresh": 9, "Recommend Sample Pair": 3}
            for title, published, yes, no in specs:
                game = games[title]
                self.fx.execute(db, "UPDATE games SET published_at=?, play_count=? WHERE id=?",
                                (published, opens[title], game["id"]))
                version_id = self.fx.fetchone(db, "SELECT id FROM game_versions WHERE game_id=?", (game["id"],))["id"]
                for index, recommend in enumerate([1] * yes + [0] * no):
                    self.fx.execute(db, """INSERT INTO game_ratings
                        (game_id,user_id,version_id,recommend,age_band,comment,comment_lang,comment_status,
                         status,creator_reply,created_at,updated_at)
                        VALUES (?,?,?,?, '', '', '', 'none','active','',?,?)""",
                        (game["id"], user_ids[index], version_id, recommend, now, now))
                recompute_totals(db, game["id"])
        # "Most recommended" left with the recommendations: old links now get "Most opened", and no
        # card carries recommendation data, however many recommendations are stored.
        legacy = self.fx.anon.get("/api/library/catalogue?sort=recommended")
        popular = self.fx.anon.get("/api/library/catalogue?sort=popular")
        self.assertEqual((legacy.status_code, popular.status_code), (200, 200))
        self.assertEqual(legacy.get_json()["filters"]["sort"], "popular")
        rows = legacy.get_json()["games"]
        self.assertEqual([row["title"] for row in rows], ["Recommend Sample Fresh", "Recommend Sample Mid",
                                                         "Recommend Sample Pair", "Recommend Sample Thin",
                                                         "Recommend Sample High"])
        self.assertEqual([row["slug"] for row in rows], [row["slug"] for row in popular.get_json()["games"]])
        self.assertFalse(any("rating" in row for row in rows))
        self.assertEqual(self.card(games["Recommend Sample High"]), {"state": "rated", "count": 50, "recommend_count": 46})
        self.assert_hidden_numbers(self.card(games["Recommend Sample Pair"]))

    def test_deleting_a_game_removes_its_rating_rows(self):
        game = self.fx.create_game(title="Recommend Sample Delete")
        other = self.fx.create_game(title="Recommend Sample Keep")
        teacher = self.teacher("teacher1")
        self.play(teacher, game)
        self.play(teacher, other)
        self.assertEqual(self.rate(teacher, game, tags=["teams"], comment="Clear on the board.").status_code, 200)
        self.assertEqual(self.rate(teacher, other).status_code, 200)
        self.assertEqual(self.fx.post(self.fx.owner, f"/dashboard/games/{game['id']}/delete", {
            "confirm_title": game["title"]
        }).status_code, 302)
        with self.fx.db() as db:
            for table in ("game_ratings", "game_plays", "game_rating_totals"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table} WHERE game_id=?", (game["id"],)).fetchone()[0], 0, table)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_rating_tags").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_ratings WHERE game_id=?", (other["id"],)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_plays WHERE game_id=?", (other["id"],)).fetchone()[0], 1)

    def test_twenty_first_save_is_rate_limited(self):
        game = self.fx.create_game(title="Recommend Sample Limit")
        teacher = self.teacher("teacher1")
        self.play(teacher, game)
        for _ in range(20):
            saved = self.rate(teacher, game)
            self.assertEqual(saved.status_code, 200, saved.get_json())
        blocked = self.rate(teacher, game)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.get_json()["error"], "Too many ratings. Please wait and try again.")
        with self.fx.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM game_ratings WHERE game_id=?", (game["id"],)).fetchone()[0], 1)

    def test_rating_strings_exist_in_every_language(self):
        root = Path(__file__).resolve().parents[1] / "app" / "static" / "revival" / "locales"
        for lang in LOCALES:
            catalog = json.loads((root / f"{lang}.json").read_text())
            for key in RATING_KEYS:
                self.assertIn(key, catalog, lang)
                value = catalog[key]
                texts = value.values() if isinstance(value, dict) else [value]
                for text in texts:
                    self.assertTrue(str(text).strip(), f"{lang}: {key}")
                    self.assertEqual(set(re.findall(r"\{(\w+)\}", key)), set(re.findall(r"\{(\w+)\}", text)), f"{lang}: {key}")


if __name__ == "__main__":
    unittest.main()
