"""Game cartridges, who is trusted with them (the owner's names, 7 Nov 2026).

Which games take a teacher's Game cartridge (only the owner's Game carousel games whose current version an admin
uploaded), what such a game receives when she chooses Insert into (play?into: only a ready game, only a cartridge
that fits it, only the cards it can show), and the rate limits a school's teachers share behind one address.
Synthetic games and accounts only.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]
HELPER = (PORTAL / "app/static/cartridges/classboard-cartridge.js").read_text(encoding="utf-8")
SAMPLE = json.loads((PORTAL / "app/services/data/cartridge_prompts.json").read_text(encoding="utf-8"))["sample"]
# Five words: three with a picture, three with a meaning, two with both; the Sea topic has no picture.
PETS = """GAME CARTRIDGE
Title: Pets
Meanings in: 繁體中文
WORDS: Pets
cat | 貓 | 🐱
dog | | 🐶
bird
WORDS: Farm
cow | 牛 | 🐮
WORDS: Sea
crab | 螃蟹
SENTENCES
I see a ___. | cat, dog
QUESTIONS
Which one barks? | dog | cat
END CARTRIDGE"""
FIT = "This lesson doesn’t fit this game."
NOT_READY = "This game can’t take lessons right now."


def game_html(line):
    """A synthetic cartridge-ready game: the line in its head and the real CC0 helper in its page."""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Trust test game</title>'
            f'<meta name="classboard-cartridge" content="{line}"></head><body><p id="title"></p><script>\n{HELPER}\n'
            "ClassBoardCartridge.onCartridge(function (cartridge) {\n"
            "  document.getElementById('title').textContent = cartridge ? cartridge.title : '';\n"
            "});\n</script></body></html>")


class TrustCase(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.admin = self.fx.login("operator")

    def teacher(self, name):
        from app.services.auth_service import hash_password
        from app.services.security import iso
        with self.fx.db() as db:
            self.fx.execute(db, """INSERT INTO users (username,email,password_hash,display_name,role,status,email_verified_at,
                auth_version,created_at,updated_at) VALUES (?,?,?,?,'teacher','active',?,1,?,?)""",
                (name, f"{name}@example.invalid", hash_password(fixtures.PASSWORD), name, iso(), iso(), iso()))
        return self.fx.login(name)

    def publish(self, client, title, line, carousel=True):
        with self.fx.post(client, "/dashboard/games/new", {"title": title, "ingest_path": "paste", "html": game_html(line),
                          "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1"}) as response:
            self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:300])
        with self.fx.db() as db:
            game = dict(self.fx.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))
        if carousel:
            with self.fx.post(self.admin, f"/admin/games/{game['id']}/status", {"carousel": "1"}) as response:
                self.assertEqual(response.status_code, 302)
        return game

    def get(self, client, path):
        with client.get(path) as response:
            return response.status_code, response.get_json(silent=True)

    def listed(self, client=None):
        status, data = self.get(client or self.fx.owner, "/api/studio/cartridge-games")
        self.assertEqual(status, 200)
        return [game["slug"] for game in data["games"]]

    def save(self, client, text):
        with self.fx.post(client, "/api/community/cartridges", {"text": text}) as response:
            self.assertEqual(response.status_code, 201, response.get_data(as_text=True)[:300])
            return response.get_json()["public_id"]


class ReadyGamesTests(TrustCase):
    def test_only_a_version_an_admin_uploaded_takes_cartridges(self):
        mine = self.publish(self.admin, "Trust admin game", "version=1; cards=4")
        theirs = self.publish(self.fx.owner, "Trust teacher game", "version=1; cards=4")
        self.assertEqual(self.listed(), [mine["slug"]], "a carousel game's own author never starts receiving words unseen")
        self.assertEqual(self.get(self.fx.owner, f"/api/studio/game/{theirs['slug']}")[1]["cartridge_check"], {"kind": "not_admin"})
        from app.services import cartridge_store
        with self.fx.db() as db:
            [(game, spec)] = cartridge_store.ready_games(db)
            self.assertEqual(cartridge_store.ready_games(db, {theirs["slug"], "no-such-game"}), [])
            self.assertEqual(cartridge_store.ready_games(db, set()), [])
        self.assertEqual((game["slug"], game["external"], spec["cards"]), (mine["slug"], False, 4), "the game as lessons.resolve gives it")
        # Trust is read now, never remembered: an admin who stops being one, or is suspended, takes her games with her.
        for change, back in (("role='teacher'", "role='admin'"), ("status='suspended'", "status='active'")):
            with self.fx.db() as db:
                self.fx.execute(db, f"UPDATE users SET {change} WHERE id=?", (self.fx.ids["operator"],))
            self.assertEqual(self.listed(), [], change)
            with self.fx.db() as db:
                self.fx.execute(db, f"UPDATE users SET {back} WHERE id=?", (self.fx.ids["operator"],))
        self.assertEqual(self.listed(), [mine["slug"]])

    def test_an_unpublished_carousel_game_takes_none(self):
        game = self.publish(self.admin, "Trust paused game", "version=1; cards=4")
        key = self.save(self.fx.owner, SAMPLE)
        self.assertEqual(self.get(self.fx.owner, f"/api/studio/cartridges/{key}/play?into={game['slug']}")[0], 200)
        with self.fx.post(self.admin, f"/admin/games/{game['id']}/status", {"status": "unpublished"}) as response:
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.get(self.fx.owner, f"/api/studio/cartridges/{key}/play?into={game['slug']}"),
                         (409, {"error": NOT_READY}))

    def test_games_that_take_none_never_crowd_out_ones_that_do(self):
        """Every carousel row is checked before the list is cut at 60."""
        from app.services import cartridge_store
        from app.services.security import iso
        ready = self.publish(self.admin, "Zz trust game", "version=1; cards=4")
        declared = json.dumps({"classboard_cartridge": {"format": 1, "ok": True, "line": "ok", "helper": True,
                               "spec": {"v": [1], "cards": 4, "pictures": False, "meanings": False, "sentences": 0, "questions": 0}}})

        def games(prefix, version):
            with self.fx.db() as db:
                for n in range(cartridge_store.MAX_READY_GAMES + 1):
                    game_id = self.fx.execute(db, """INSERT INTO games (public_id, slug, owner_id, title, status, licence_id,
                        published_at, created_at, updated_at) VALUES (?,?,?,?, 'published', ?, ?, ?, ?)""",
                        (f"{prefix}{n:030x}", f"{prefix}-{n:02d}", self.fx.ids["operator"], f"{prefix.title()} {n:02d}",
                         self.fx.licence, iso(), iso(), iso())).lastrowid
                    if version:
                        self.fx.execute(db, """INSERT INTO game_versions (game_id, version_number, validation_json, created_at, created_by)
                            VALUES (?, 1, ?, ?, ?)""", (game_id, declared, iso(), self.fx.ids["operator"]))
                    self.fx.execute(db, "INSERT INTO game_carousel (game_id, added_by, added_at) VALUES (?,?,?)",
                                    (game_id, self.fx.ids["operator"], iso()))
        games("aa", version=False)
        self.assertEqual(self.listed(), [ready["slug"]], "61 games that take none come first by title, and the ready one is still there")
        games("bb", version=True)
        listed = self.listed()
        self.assertEqual(listed, [f"bb-{n:02d}" for n in range(cartridge_store.MAX_READY_GAMES)], "at most 60, cut after checking")
        with self.fx.db() as db:
            self.assertEqual([game["slug"] for game, _ in cartridge_store.ready_games(db, {ready["slug"]})], [ready["slug"]],
                             "naming the game finds it beyond the cut")
        key = self.save(self.fx.owner, SAMPLE)
        self.assertEqual(self.get(self.fx.owner, f"/api/studio/cartridges/{key}/play?into={ready['slug']}")[0], 200)


class PlayIntoTests(TrustCase):
    def play(self, key, into=None, client=None):
        path = f"/api/studio/cartridges/{key}/play" + ("" if into is None else "?into=" + quote(into, safe=""))
        return self.get(client or self.fx.owner, path)

    def test_a_ready_game_gets_only_the_cards_with_pictures_it_asked_for(self):
        game = self.publish(self.admin, "Trust picture game", "version=1; cards=3; pictures=yes")
        key = self.save(self.fx.owner, SAMPLE)
        status, played = self.play(key, game["slug"])
        self.assertEqual(status, 200)
        self.assertEqual(set(played), {"version", "title", "summary", "cartridge"})
        self.assertEqual(set(played["cartridge"]), {"format", "title", "taught_in", "meanings_in", "groups", "cards", "sentences", "questions"})
        self.assertEqual((played["title"], played["version"], len(played["cartridge"]["cards"])), ("My body", 1, 16))
        self.assertTrue(all(card["emoji"] for card in played["cartridge"]["cards"]), "never a word without its picture")
        self.assertEqual((played["summary"]["cards"], played["summary"]["cards_with_emoji"]), (16, 16), "the summary is of what was sent")
        self.assertNotIn("Unit 3", json.dumps(played, ensure_ascii=False), "never the private From note")
        status, whole = self.play(key)
        self.assertEqual((status, len(whole["cartridge"]["cards"]), whole["summary"]["cards"]), (200, 19, 19),
                         "without a game named (the free starter quiz) the whole cartridge, as before")

    def test_a_meanings_game_gets_only_the_cards_with_meanings(self):
        game = self.publish(self.admin, "Trust meanings game", "version=1; cards=3; meanings=yes")
        both = self.publish(self.admin, "Trust both game", "version=1; cards=2; pictures=yes; meanings=yes")
        key = self.save(self.fx.owner, PETS)
        status, played = self.play(key, game["slug"])
        self.assertEqual((status, [card["word"] for card in played["cartridge"]["cards"]]), (200, ["cat", "cow", "crab"]))
        status, played = self.play(key, both["slug"])
        self.assertEqual([card["word"] for card in played["cartridge"]["cards"]], ["cat", "cow"])
        self.assertEqual(played["cartridge"]["groups"], ["Pets", "Farm"], "the Sea topic has no word with a picture")
        three = self.publish(self.admin, "Trust both three game", "version=1; cards=3; pictures=yes; meanings=yes")
        self.assertEqual(self.play(key, three["slug"]), (409, {"error": FIT, "reason": {"kind": "both", "count": 3}}),
                         "three with pictures and three with meanings are not three with both")

    def test_a_cartridge_that_does_not_fit_says_why(self):
        questions = self.publish(self.admin, "Trust quiz game", "version=1; cards=4; questions=10")
        gaps = self.publish(self.admin, "Trust gap game", "version=1; cards=4; gaps=3")
        key = self.save(self.fx.owner, SAMPLE)
        self.assertEqual(self.play(key, questions["slug"]), (409, {"error": FIT, "reason": {"kind": "questions", "count": 10}}))
        self.assertEqual(self.play(key, gaps["slug"]), (409, {"error": FIT, "reason": {"kind": "gaps", "count": 3}}),
                         "two sentences with a gap, three asked for")

    def test_a_game_that_takes_no_cartridges_gets_nothing(self):
        theirs = self.publish(self.fx.owner, "Trust teacher only game", "version=1; cards=4")
        outside = self.publish(self.admin, "Trust outside game", "version=1; cards=4", carousel=False)
        ready = self.publish(self.admin, "Trust ready game", "version=1; cards=4")
        key = self.save(self.fx.owner, SAMPLE)
        self.assertEqual(self.play(key, ready["slug"])[0], 200)
        for into in (theirs["slug"], outside["slug"], "no-such-game", "", ready["slug"].upper(), ready["slug"] + "\n",
                     "../" + ready["slug"], ready["slug"] + ",x", "x" * 81, "\x00"):
            self.assertEqual(self.play(key, into), (409, {"error": NOT_READY}), repr(into))
        # Only her own active cartridge: everyone else gets the same 404 before any game is looked at.
        for client in (self.teacher("teacher2"), self.admin):
            self.assertEqual(self.play(key, ready["slug"], client), (404, {"error": "This lesson is unavailable."}))
        with self.fx.post(self.fx.owner, f"/api/community/cartridges/{key}/archive", {"revision": 1}) as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.play(key, ready["slug"])[0], 404, "an archived cartridge plays nowhere")


class RateLimitTests(TrustCase):
    def test_one_address_serves_several_keys_and_each_keeps_its_own_number(self):
        from app.services import rate_limit
        now = rate_limit.utcnow()
        with mock.patch.object(rate_limit, "utcnow", return_value=now), \
                self.fx.app.test_request_context("/", environ_base={"REMOTE_ADDR": "198.51.100.20"}):
            def tries(action, key, count, **limits):
                return [rate_limit.check_rate_limit(action, key=key, window_seconds=3600, **limits)[0] for _ in range(count)]
            # A try its own key refuses never reaches the address: five keys make four tries each and are refused a
            # fifth, and the address has counted only the twenty it allowed.
            for key in ("1", "2", "3", "4", "5"):
                self.assertEqual(tries("trust.shared", key, 5, limit=20, key_limit=4), [True] * 4 + [False], key)
            self.assertEqual(tries("trust.shared", "6", 1, limit=20, key_limit=4), [False], "the address keeps its own limit")
            # Every other caller is unchanged: the key gets half the address's number, at least 3, and every try counts
            # against the address, refused or not.
            self.assertEqual(tries("trust.default", "9", 6, limit=10), [True] * 5 + [False])
            self.assertEqual(tries("trust.default", "8", 5, limit=10), [True] * 4 + [False], "the sixth try of key 9 counted")
            self.assertEqual(tries("trust.small", "9", 4, limit=4), [True] * 3 + [False])

    def test_one_teachers_refused_tries_never_use_up_her_schools_address(self):
        """After 600 tries from one teacher (60 allowed, 540 refused), a colleague at the same address still makes
        her first cartridge: refused tries count against the teacher's own number only."""
        from app.services import rate_limit
        colleague = self.teacher("teacher2")
        now = rate_limit.utcnow()
        with mock.patch.object(rate_limit, "utcnow", return_value=now):
            token = self.fx.csrf(self.fx.owner)
            said = []
            for _ in range(600):
                with self.fx.owner.post("/api/community/cartridges", data={"text": "Hello", "csrf_token": token}) as response:
                    said.append(response.status_code)
            self.assertEqual(said, [400] * 60 + [429] * 540)
            with self.fx.post(colleague, "/api/community/cartridges", {"text": SAMPLE}) as response:
                self.assertEqual(response.status_code, 201, response.get_data(as_text=True)[:300])

    def test_teachers_behind_one_address_each_keep_their_own_tries(self):
        """A school's teachers share one address: each still makes 60 cartridges an hour (the old rule gave the
        whole address 60 and each teacher 30)."""
        from app.services import rate_limit
        teachers = [self.fx.owner, self.teacher("teacher2"), self.teacher("teacher3")]
        now = rate_limit.utcnow()
        with mock.patch.object(rate_limit, "utcnow", return_value=now):
            for client in teachers:
                token = self.fx.csrf(client)
                said = []
                for _ in range(61):
                    with client.post("/api/community/cartridges", data={"text": "Hello", "csrf_token": token}) as response:
                        said.append((response.status_code, response.get_json(silent=True)["error"]))
                self.assertEqual(said, [(400, "No lesson was found in this text. Use the sample or template to see the format.")] * 60
                                 + [(429, "Too many tries. Please wait a little and try again.")], "every try counts, saved or not")

    def test_the_stated_numbers_per_teacher(self):
        from app.routes import cartridges as routes
        from app.services.rate_limit import check_rate_limit
        key = self.save(self.fx.owner, SAMPLE)
        with mock.patch.object(routes, "check_rate_limit", wraps=check_rate_limit) as limited:
            for path, data in (("/check", {"text": SAMPLE}), ("", {"text": SAMPLE}), (f"/{key}/save", {"text": SAMPLE, "revision": 1}),
                               (f"/{key}/archive", {"revision": 1}), (f"/{key}/restore", {"revision": 2})):
                with self.fx.post(self.fx.owner, "/api/community/cartridges" + path, data) as response:
                    self.assertLess(response.status_code, 300, path)
        calls = [(call.args[0], call.kwargs["key_limit"], call.kwargs["limit"], call.kwargs["window_seconds"])
                 for call in limited.call_args_list]
        self.assertEqual(calls, [("cartridges.check", 1200, 12000, 3600), ("cartridges.create", 60, 600, 3600),
                                 ("cartridges.save", 240, 2400, 3600), ("cartridges.save_day", 800, 8000, 86400),
                                 ("cartridges.status", 120, 1200, 3600), ("cartridges.status", 120, 1200, 3600)],
                         "per teacher as stated; the address ten times as many")
        self.assertTrue(all(call.kwargs["key"] == str(self.fx.ids["creator"]) for call in limited.call_args_list))


if __name__ == "__main__":
    unittest.main()
