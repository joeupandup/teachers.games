"""Cartridge-ready games and Insert into (the owner's names, 7 Nov 2026).

The owner provides the games: one line in a game's head and the CC0 helper make it take a teacher's Game cartridge.
Synthetic games and accounts only; FIXTURE_GAME is a test game for tests and the browser gate, never an upload to
hosting or a release file.
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from test_home_page import NODE

PORTAL = Path(__file__).resolve().parents[1]
HELPER = (PORTAL / "app/static/cartridges/classboard-cartridge.js").read_text(encoding="utf-8")
BRIDGE = (PORTAL / "app/static/revival/board-messages.js").read_text(encoding="utf-8")
APP_JS = (PORTAL / "app/static/revival/app.js").read_text(encoding="utf-8")
SAMPLE = json.loads((PORTAL / "app/services/data/cartridge_prompts.json").read_text(encoding="utf-8"))["sample"]

FIXTURE_GAME = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Cartridge test game</title>
<meta name="classboard-cartridge" content="version=1; cards=4; pictures=yes">
<style>body{margin:0;padding:24px;font:28px/1.4 sans-serif;background:#13254a;color:#fff}</style></head>
<body><h1 id="title">Cartridge test game</h1><p id="first"></p><p id="question"></p><p id="from"></p>
<script>
HELPER
ClassBoardCartridge.fallback = {format: 'cbg-cartridge/1', title: 'Fruit', taught_in: 'en', meanings_in: '', groups: [],
  cards: [{word: 'apple', meaning: '', emoji: '🍎', group: ''}, {word: 'banana', meaning: '', emoji: '🍌', group: ''},
          {word: 'grapes', meaning: '', emoji: '🍇', group: ''}, {word: 'pear', meaning: '', emoji: '🍐', group: ''}],
  sentences: [], questions: [{q: 'Which one is red?', answer: 'apple', wrong: ['banana']}]};
ClassBoardCartridge.onCartridge(function (cartridge, session, fromBoard) {
  if (!cartridge) return;
  document.getElementById('title').textContent = cartridge.title;
  document.getElementById('first').textContent = (cartridge.cards[0].emoji || '') + ' ' + cartridge.cards[0].word;
  document.getElementById('question').textContent = cartridge.questions[0] ? cartridge.questions[0].q : '';
  document.getElementById('from').textContent = fromBoard ? 'from the board' : 'own words';
});
</script></body></html>""".replace("HELPER", HELPER)


def load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, PORTAL / f"app/services/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LineTests(unittest.TestCase):
    def setUp(self):
        self.ready = load("cartridge_ready")

    def test_the_line_says_what_the_game_needs(self):
        parse = self.ready.parse_line
        self.assertEqual(parse("version=1; cards=4; pictures=yes"),
                         {"v": [1], "cards": 4, "pictures": True, "meanings": False, "sentences": 0, "gaps": 0, "questions": 0})
        self.assertEqual(parse("version=1,2; questions=10; meanings=no; colours=many")["questions"], 10, "unknown keys are ignored")
        self.assertEqual(parse("version=1")["cards"], 4, "four words unless the game says")
        self.assertEqual(parse("version=1; sentences=3; gaps=2")["gaps"], 2, "sentences with a ___ gap")
        for bad in ("version=2", "cards=4", "version=1; cards=201", "version=1; pictures=maybe", "version=1; cards=four",
                    "version=1; cards", "version=1; gaps=-1", "x" * 301, "", None):
            self.assertIsNone(parse(bad), bad)

    def test_a_line_never_asks_for_more_than_a_cartridge_holds(self):
        limits = load("cartridges").LIMITS
        self.assertEqual({key: high for key, (_, high, _) in self.ready.NUMBERS.items()},
                         {"cards": limits["cards"], "sentences": limits["sentences"], "gaps": limits["sentences"],
                          "questions": limits["questions"]}, "a sentence with a gap is still one of the sentences")
        parse = self.ready.parse_line
        self.assertEqual(parse("version=1; cards=200; sentences=100; gaps=100; questions=60")["questions"], 60)
        for key, most in (("cards", 200), ("sentences", 100), ("gaps", 100), ("questions", 60)):
            self.assertIsNone(parse(f"version=1; {key}={most + 1}"), f"{key}: more than a cartridge holds is unreadable")

    def test_only_a_real_meta_tag_counts(self):
        spec = self.ready.spec_from_html
        self.assertEqual(spec('<head><META NAME="ClassBoard-Cartridge" content="version=1; cards=6"></head>')[1]["cards"], 6)
        self.assertEqual(spec('<meta name="classboard-cartridge" content="version=1; cards=2"><meta name="classboard-cartridge" content="version=1; cards=9">')[1]["cards"], 2,
                         "the first line wins")
        self.assertEqual(spec('<!-- <meta name="classboard-cartridge" content="version=1"> -->')[0], "missing", "never in a comment")
        self.assertEqual(spec('<script>var a = \'<meta name="classboard-cartridge" content="version=1">\';</script>')[0], "missing", "never in a script")
        self.assertEqual(spec('<meta name="classboard-cartridge" content="version=7">')[0], "unreadable")
        self.assertEqual(spec("x" * 70_000 + '<meta name="classboard-cartridge" content="version=1">')[0], "missing", "the head only: 64 KB")

    def test_only_a_meta_in_the_head_counts(self):
        """Outside review G-01 (18 Nov 2026): a meta in <noscript>, <template> or the body is not a line."""
        spec = self.ready.spec_from_html
        meta = '<meta name="classboard-cartridge" content="version=1; cards=4">'
        self.assertEqual(spec(f"<head>{meta}</head>")[0], "ok")
        self.assertEqual(spec(f"<!doctype html><title>t</title>{meta}<body></body>")[0], "ok", "an implied head counts")
        for page in (f"<head><noscript>{meta}</noscript></head>", f"<head><template>{meta}</template></head>",
                     f"<head></head><body>{meta}</body>", f"<head></head>{meta}", f"<body>{meta}</body>"):
            self.assertEqual(spec(page)[0], "missing", page)
        self.assertEqual(spec(f"<head><noscript>x</noscript>{meta}</head>")[0], "ok", "after a closed noscript")

    def test_fits_says_why_not(self):
        fits = self.ready.fits
        spec = {"cards": 4, "pictures": True, "meanings": False, "sentences": 0, "questions": 2}
        self.assertIsNone(fits(spec, {"cards": 5, "cards_with_emoji": 4, "questions": 2}))
        self.assertEqual(fits(spec, {"cards": 3}), {"kind": "cards", "count": 4})
        self.assertEqual(fits(spec, {"cards": 5, "cards_with_emoji": 3}), {"kind": "pictures", "count": 4})
        self.assertEqual(fits(spec, {"cards": 5, "cards_with_emoji": 5, "questions": 1}), {"kind": "questions", "count": 2})
        spec = {"cards": 2, "pictures": False, "meanings": False, "sentences": 2, "gaps": 1, "questions": 2}
        self.assertEqual(fits(spec, {"cards": 2, "sentences": 1}), {"kind": "sentences", "count": 2}, "sentences, then gaps")
        self.assertEqual(fits(spec, {"cards": 2, "sentences": 3, "gap_sentences": 0}), {"kind": "gaps", "count": 1}, "gaps, then questions")
        self.assertIsNone(fits(spec, {"cards": 2, "sentences": 3, "gap_sentences": 1, "questions": 2}))

    def test_too_few_words_with_both_is_its_own_reason(self):
        """A game that needs pictures and meanings shows only the words that have both: when those are short, she is
        told so, not that she lacks meanings she already has."""
        fits = self.ready.fits
        spec = {"cards": 3, "pictures": True, "meanings": True, "sentences": 2, "gaps": 0, "questions": 0}
        have = {"cards": 5, "cards_with_emoji": 3, "cards_with_meaning": 3, "cards_with_both": 2, "sentences": 1}
        self.assertEqual(fits(spec, have), {"kind": "both", "count": 3}, "words with both, before sentences")
        self.assertEqual(fits(spec, {**have, "cards_with_meaning": 2}), {"kind": "meanings", "count": 3}, "meanings, then both")
        self.assertEqual(fits(spec, {**have, "cards_with_emoji": 2}), {"kind": "pictures", "count": 3}, "pictures, then meanings")
        self.assertEqual(fits(spec, {**have, "cards_with_both": 3}), {"kind": "sentences", "count": 2}, "both, then sentences")
        self.assertIsNone(fits({"cards": 3, "pictures": True}, {**have, "cards_with_meaning": 0, "cards_with_both": 0}),
                          "a game that needs only pictures never asks for both")
        older = {"cards": 5, "cards_with_emoji": 3, "cards_with_meaning": 3, "sentences": 2}
        self.assertIsNone(fits(spec, older), "a summary saved before the count: the smaller of the two (for_game checks the cards)")

    def test_a_game_gets_only_the_cards_it_can_show(self):
        cartridge = {"format": "cbg-cartridge/1", "title": "Pets", "taught_in": "en", "meanings_in": "zh-TW",
                     "groups": ["Pets", "Farm", "Sea"],
                     "cards": [{"word": "cat", "meaning": "貓", "emoji": "🐱", "group": "Pets"},
                               {"word": "dog", "meaning": "", "emoji": "🐶", "group": "Pets"},
                               {"word": "crab", "meaning": "螃蟹", "emoji": "", "group": "Sea"},
                               {"word": "cow", "meaning": "牛", "emoji": "🐮", "group": "Farm"}],
                     "sentences": [{"text": "I see a ___.", "fills": ["cat"], "group": ""}], "questions": []}
        summary = {"cards": 4, "cards_with_emoji": 3, "cards_with_meaning": 3, "sentences": 1, "gap_sentences": 1}

        def needs(**spec):
            return {"cards": 2, "pictures": False, "meanings": False, "sentences": 0, "gaps": 0, "questions": 0, **spec}
        for_game = self.ready.for_game
        reason, sent = for_game(needs(pictures=True), cartridge, summary)
        self.assertIsNone(reason)
        self.assertEqual(([card["word"] for card in sent["cards"]], sent["groups"]), (["cat", "dog", "cow"], ["Pets", "Farm"]),
                         "only cards with a picture, and a topic left empty goes")
        reason, sent = for_game(needs(meanings=True), cartridge, summary)
        self.assertEqual(([card["word"] for card in sent["cards"]], sent["groups"]), (["cat", "crab", "cow"], ["Pets", "Farm", "Sea"]))
        self.assertEqual(for_game(needs(), cartridge, summary)[1]["cards"], cartridge["cards"], "a game that needs neither gets every card")
        self.assertEqual(for_game(needs(cards=2, pictures=True, meanings=True), cartridge, summary)[1]["cards"],
                         [cartridge["cards"][0], cartridge["cards"][3]])
        self.assertEqual(for_game(needs(cards=3, pictures=True, meanings=True), cartridge, summary), ({"kind": "both", "count": 3}, None),
                         "three with pictures and three with meanings, but only two with both (a summary without the count)")
        self.assertEqual(for_game(needs(cards=3, pictures=True, meanings=True), cartridge, {**summary, "cards_with_both": 2}),
                         ({"kind": "both", "count": 3}, None), "the same reason when the summary has the count")
        self.assertEqual(for_game(needs(gaps=2), cartridge, summary), ({"kind": "gaps", "count": 2}, None))
        self.assertEqual(len(cartridge["cards"]), 4, "the cartridge itself is never changed")

    def test_the_owner_is_told_everything_the_game_needs(self):
        check = self.ready.owner_check
        line = {"v": [1], "cards": 6, "pictures": True, "meanings": False, "sentences": 2, "gaps": 1, "questions": 60}

        def version(**declared):
            value = {"format": 1, "ok": True, "line": "ok", "helper": True, "spec": line, **declared}
            return {"validation_json": json.dumps({"classboard_cartridge": value})}
        self.assertEqual(check(version(), True, True), {"kind": "ready", "spec": {
            "cards": 6, "pictures": True, "meanings": False, "sentences": 2, "gaps": 1, "questions": 60}}, "not only the words")
        self.assertEqual(check(version(), True, False), {"kind": "not_admin"}, "in the carousel, but not an admin's upload")
        self.assertEqual(check(version(), False, True), {"kind": "not_carousel"})
        self.assertEqual(check(version(ok=False, helper=False), True, True), {"kind": "no_helper"})
        self.assertEqual(check(version(ok=False, line="unreadable", spec=None), True, True), {"kind": "unreadable"})
        self.assertEqual(check(version(spec={**line, "questions": 100}), True, True), {"kind": "unreadable"},
                         "a line read before the limits changed takes no cartridges")
        self.assertIsNone(check({"validation_json": "{}"}, True, True), "a game without the line hears nothing")
        self.assertIsNone(check(None, True, True))


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def publish(self, client, title, html):
        with self.fx.post(client, "/dashboard/games/new", {"title": title, "ingest_path": "paste", "html": html,
                          "licence_id": str(self.fx.licence), "action": "publish", "ownership_attested": "1"}) as response:
            self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:300])
        with self.fx.db() as db:
            game = dict(self.fx.fetchone(db, "SELECT * FROM games WHERE title=?", (title,)))
            version = dict(self.fx.fetchone(db, "SELECT * FROM game_versions WHERE game_id=? ORDER BY version_number DESC", (game["id"],)))
        return game, json.loads(version["validation_json"])

    def test_the_line_is_read_once_at_upload_and_never_blocks_a_publish(self):
        _, ready = self.publish(self.fx.owner, "Cartridge Ready Game", FIXTURE_GAME)
        self.assertEqual(ready["classboard_cartridge"], {"format": 1, "ok": True, "line": "ok", "helper": True,
                         "spec": {"v": [1], "cards": 4, "pictures": True, "meanings": False, "sentences": 0, "gaps": 0, "questions": 0}})
        _, plain = self.publish(self.fx.owner, "Cartridge Plain Game", "<!doctype html><title>x</title><p>Hello</p>")
        self.assertNotIn("classboard_cartridge", plain, "today's games are left exactly as they are")
        _, bare = self.publish(self.fx.owner, "Cartridge Bare Line", FIXTURE_GAME.replace(HELPER, ""))
        self.assertEqual((bare["classboard_cartridge"]["ok"], bare["classboard_cartridge"]["helper"]), (False, False))
        _, odd = self.publish(self.fx.owner, "Cartridge Odd Line", FIXTURE_GAME.replace("version=1; cards=4", "version=9"))
        self.assertEqual((odd["classboard_cartridge"]["ok"], odd["classboard_cartridge"]["line"]), (False, "unreadable"))

    def test_the_owner_is_told_and_only_carousel_games_take_cartridges(self):
        # The owner's games are an admin's uploads (only a game's own creator uploads its versions).
        admin = self.fx.login("operator")
        game, _ = self.publish(admin, "Cartridge Owner Game", FIXTURE_GAME)
        with admin.get(f"/api/studio/game/{game['slug']}") as response:
            self.assertEqual(response.get_json()["cartridge_check"], {"kind": "not_carousel"})
        with self.fx.anon.get(f"/api/library/game/{game['slug']}") as response:
            self.assertNotIn("cartridge_check", response.get_json(), "only for the owner and admins")
        with self.fx.owner.get(f"/api/studio/game/{game['slug']}") as response:
            self.assertNotIn("cartridge_check", response.get_json(), "nor for other teachers")
        with self.fx.owner.get("/api/studio/cartridge-games") as response:
            self.assertEqual(response.get_json()["games"], [], "not in the carousel: no cartridges")
        with self.fx.post(admin, f"/admin/games/{game['id']}/status", {"carousel": "1"}) as response:
            self.assertEqual(response.status_code, 302)
        with admin.get(f"/api/studio/game/{game['slug']}") as response:
            self.assertEqual(response.get_json()["cartridge_check"], {"kind": "ready", "spec": {
                "cards": 4, "pictures": True, "meanings": False, "sentences": 0, "gaps": 0, "questions": 0}})
        with self.fx.owner.get("/api/studio/cartridge-games") as response:
            games = response.get_json()["games"]
        self.assertEqual([(g["slug"], g["cartridge"]["cards"], g["cartridge"]["pictures"]) for g in games], [(game["slug"], 4, True)])
        self.assertEqual(set(games[0]), {"slug", "title", "thumbnail", "cartridge"}, "debranded: no creator or account")
        # A teacher's own game in the carousel: a version she uploads never starts receiving teachers' words unseen.
        own, _ = self.publish(self.fx.owner, "Cartridge Teacher Game", FIXTURE_GAME)
        with self.fx.post(admin, f"/admin/games/{own['id']}/status", {"carousel": "1"}) as response:
            self.assertEqual(response.status_code, 302)
        with self.fx.owner.get(f"/api/studio/game/{own['slug']}") as response:
            self.assertEqual(response.get_json()["cartridge_check"], {"kind": "not_admin"})
        with self.fx.owner.get("/api/studio/cartridge-games") as response:
            self.assertEqual([g["slug"] for g in response.get_json()["games"]], [game["slug"]])
        with self.fx.anon.get("/api/studio/cartridge-games") as response:
            self.assertEqual(response.status_code, 401)
        with self.fx.anon.get("/api/library/cartridge-games") as response:
            self.assertEqual(response.status_code, 404)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class MessageTests(unittest.TestCase):
    def test_the_helper_stays_small_offline_and_old_browser_friendly(self):
        body = HELPER[HELPER.index("(function () {"):]
        self.assertTrue(HELPER.startswith("/* classboard-cartridge-helper v1 start · CC0 1.0"))
        self.assertTrue(HELPER.rstrip().endswith("/* classboard-cartridge-helper v1 end */"))
        for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "open(", "parent.location",
                          "https://", "http://", "localStorage", "sessionStorage", "?.", "=>", "`", "let ", "const ", "eval(", "innerHTML"):
            self.assertNotIn(forbidden, HELPER, forbidden)
        self.assertIn("event.source !== window.parent", body, "only the board itself is listened to")
        self.assertLess(len(HELPER.splitlines()), 110)

    def test_the_board_answers_only_its_own_sandboxed_frame(self):
        self.assertIn("if (event.origin !== 'null') return;", BRIDGE, "game frames are always sandboxed")
        self.assertIn("event.source === link.frame.contentWindow", BRIDGE)
        self.assertIn("if (size > MAX_IN) return;", BRIDGE)
        self.assertIn("link.answers >= PER_LOAD", BRIDGE, "three answers per page load at most")
        self.assertNotIn("innerHTML", BRIDGE, "nothing a game sends is drawn as markup")
        # The link, and so its key, is made before the game loads, and the game's address carries the key only when a
        # cartridge goes with it (an ordinary game's own #fragment stays as it was).
        made = APP_JS.find("quickLink?.detach();quickLink=boardLink(frame,chosen,'sheet');")
        loaded = APP_JS.find("frame.src=chosen?.cartridge&&quickLink?.address?quickLink.address(address):address;", made)
        self.assertTrue(0 <= made < loaded < made + 300, "the link is ready, and gives the address, before the game loads")
        # A chosen cartridge is read for that game before its play page is opened (and counted).
        read = APP_JS.find("const chosen=await played;if(!sheet.isConnected)return;")
        opened = APP_JS.find("const response=await fetch(base+'/games/'+encodeURIComponent(slug)+'/play?lang='+language")
        self.assertTrue(0 <= read < opened, "a refused cartridge never opens the game's play page")
        self.assertIn("cartridgeId=/^[0-9a-f]{32}$/.test(trigger.dataset.cartridge||'')", APP_JS)

    def test_a_cartridge_reaches_a_game_and_the_game_answers(self):
        """The real helper and the real board side talk through a stand-in for postMessage. (More, with page loads
        and timing: test_board_messages.)"""
        script = r"""
const listeners = {board: [], game: []};
const copy = data => JSON.parse(JSON.stringify(data));
const board = {}, game = {}, said = [];
// A message to the board comes from the game's sandboxed frame (origin "null"); one to the game comes from the board.
board.postMessage = data => { said.push(copy(data)); listeners.board.forEach(fn => fn({data: copy(data), source: game, origin: 'null'})); };
game.postMessage = data => listeners.game.forEach(fn => fn({data: copy(data), source: board, origin: 'https://portal'}));
const frame = {isConnected: true, contentWindow: game, addEventListener() {}};
// The board's side.
globalThis.addEventListener = (type, fn) => { if (type === 'message') listeners.board.push(fn); };
""" + BRIDGE + r"""
const cartridge = {format: 'cbg-cartridge/1', title: 'My body', cards: [{word: 'head', emoji: '🙂'}], sentences: [], questions: []};
const answers = [];
const link = CBGBoardMessages.attach(frame, {cartridge, mode: 'sheet', ui: 'en', onReady: r => answers.push(r)});
// The board opens the game at the address it gives: the board's key travels in the fragment.
const address = link.address('/play-frame/cartridge-test-game?lang=en');
// The game's side, with the helper.
globalThis.window = {parent: board, location: {hash: address.slice(address.indexOf('#'))},
  addEventListener: (type, fn) => { if (type === 'message') listeners.game.push(fn); }, crypto: globalThis.crypto};
globalThis.document = {readyState: 'complete'};
globalThis.setTimeout = fn => fn();
let ticks = 0;
globalThis.setInterval = () => ++ticks;
globalThis.clearInterval = () => {};
""" + HELPER + r"""
const played = [];
window.ClassBoardCartridge.onCartridge((c, s, fromBoard) => { played.push([c && c.title, fromBoard, s && s.mode]); });
setTimeout(() => {});
console.log(JSON.stringify({played, answers, said, address, others: window.ClassBoardCartridge.others({word: 'x'}, 3).map(c => c.word)}));
"""
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        key = out["address"].rpartition("#classboard=")[2]
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(out["said"][0], {"type": "hello", "accepts": [1], "board": key, "classboard": 1}, "the hello carries the key")
        self.assertEqual(out["played"], [["My body", True, "sheet"]], "the game plays the teacher's cartridge")
        self.assertEqual(out["answers"], [{"fits": True, "own": False}], "said once, after the game's function started")
        self.assertEqual(out["others"], ["head"])


if __name__ == "__main__":
    unittest.main()
