"""Board messages for Game cartridges (the owner's names, 7 Nov 2026): the board's key, the game's first answer,
and a 'ready' heard once per answer.

The real board side (static/revival/board-messages.js) and the real CC0 helper (static/cartridges/
classboard-cartridge.js) run in Node inside a small stand-in for a browser: messages, timers and page events are
tasks run one at a time, the frame keeps one window object for every page it shows (as a browser's frame does), and
a page that has been navigated away hears nothing more. Synthetic cartridges only.
"""
import importlib.util
import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_home_page import NODE

PORTAL = Path(__file__).resolve().parents[1]
HELPER = (PORTAL / "app/static/cartridges/classboard-cartridge.js").read_text(encoding="utf-8")
BRIDGE = (PORTAL / "app/static/revival/board-messages.js").read_text(encoding="utf-8")

WORLD = r"""
'use strict';
const HELPER = __HELPER__, BRIDGE = __BRIDGE__;
const copy = data => JSON.parse(JSON.stringify(data));
// One task at a time, in order, as in a browser: messages, page events and timers.
let clock = 0, ids = 0, current = null;
const tasks = [], timers = [];
const later = fn => { tasks.push(fn); };
function settle(ms = 0) {
  const end = clock + ms;
  for (;;) {
    while (tasks.length) tasks.shift()();
    const due = timers.filter(t => t.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
    if (!due) break;
    clock = due.at;
    if (due.every && !due.page.gone) due.at += due.every; else timers.splice(timers.indexOf(due), 1);
    if (!due.page.gone) due.fn();
  }
  clock = end;
}
Date.now = () => clock;
// The board: the real board side, listening on the portal page.
const toBoard = [];
globalThis.addEventListener = (type, fn) => { if (type === 'message') toBoard.push(fn); };
new Function(BRIDGE)();
const frameEvents = {};
const frame = {
  isConnected: true,
  // One window object for every page the frame shows; a message reaches the page it was sent to, if still there.
  contentWindow: {postMessage(data) { const page = current; later(() => { if (page && !page.gone) page.hear(copy(data)); }); }},
  addEventListener(type, fn) { (frameEvents[type] ||= []).push(fn); },
  removeEventListener(type, fn) { frameEvents[type] = (frameEvents[type] || []).filter(f => f !== fn); },
};
// The frame's load event, which a browser fires after the page (and its pictures) has loaded.
const loaded = () => later(() => (frameEvents.load || []).slice().forEach(fn => fn()));
const readies = [];
const attach = cartridge => CBGBoardMessages.attach(frame, {cartridge, mode: 'sheet', ui: 'en', onReady: r => readies.push(r)});
const fragment = address => address.slice(address.indexOf('#'));
// A page with the real helper, in the frame (it replaces the page there) or in its own tab. hash: its #fragment.
function open(hash, {framed = true} = {}) {
  if (framed && current) current.gone = true;
  const on = {message: [], DOMContentLoaded: []};
  const page = {sent: [], got: [], played: [], gone: false};
  const win = {location: {hash}, crypto: globalThis.crypto, addEventListener: (type, fn) => { (on[type] ||= []).push(fn); }};
  const board = {postMessage(data) {
    page.sent.push(copy(data));
    const source = frame.contentWindow;
    later(() => toBoard.forEach(fn => fn({data: copy(data), source, origin: 'null'})));
  }};
  win.parent = framed ? board : win;
  if (!framed) win.postMessage = data => { page.sent.push(copy(data)); };
  page.hear = data => { page.got.push(data); on.message.forEach(fn => fn({data, source: win.parent, origin: 'https://portal.example'})); };
  const doc = {readyState: 'loading', addEventListener: win.addEventListener};
  const setTimeout = (fn, ms) => { timers.push({id: ++ids, at: clock + (ms || 0), fn, page}); return ids; };
  const setInterval = (fn, ms) => { timers.push({id: ++ids, at: clock + ms, every: ms, fn, page}); return ids; };
  const clearInterval = id => { const i = timers.findIndex(t => t.id === id); if (i >= 0) timers.splice(i, 1); };
  new Function('window', 'document', 'setTimeout', 'setInterval', 'clearInterval', HELPER)(win, doc, setTimeout, setInterval, clearInterval);
  page.api = win.ClassBoardCartridge;
  // The page has been read: DOMContentLoaded, when the helper first says hello.
  page.parsed = () => later(() => { doc.readyState = 'interactive'; on.DOMContentLoaded.forEach(fn => fn()); });
  // A message the page sends itself, without the helper.
  page.say = data => board.postMessage(data);
  if (framed) current = page;
  return page;
}
const card = (word, emoji) => ({word, meaning: '', emoji, group: ''});
const FRUIT = {format: 'cbg-cartridge/1', title: 'Fruit', taught_in: 'en', meanings_in: '', groups: [],
  cards: [card('apple', '🍎'), card('banana', '🍌'), card('grapes', '🍇'), card('pear', '🍐')], sentences: [], questions: []};
const BODY = {format: 'cbg-cartridge/1', title: 'My body', taught_in: 'en', meanings_in: '', groups: [],
  cards: [card('head', '🙂'), card('hand', '✋'), card('foot', '🦶'), card('eye', '👁️')],
  sentences: [{text: 'Touch your ___.', fills: ['head'], group: ''}], questions: []};
// The fixture game's own script: its own words first, then its start function, which may refuse a cartridge.
function setUp(page, refuse = '') {
  page.api.fallback = FRUIT;
  page.api.onCartridge((cartridge, session, fromBoard) => {
    page.played.push([cartridge.title, fromBoard, session.mode || '']);
    if (refuse && cartridge.title !== 'Fruit') return refuse;
  });
}
const types = page => page.sent.map(m => m.type);
"""


def run(scenario):
    script = WORLD.replace("__HELPER__", json.dumps(HELPER)).replace("__BRIDGE__", json.dumps(BRIDGE)) + scenario
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class KeyTests(unittest.TestCase):
    def test_a_page_the_game_links_to_gets_none_not_the_cartridge(self):
        out = run(r"""
const link = attach(BODY), address = link.address('/play-frame/cartridge-test-game?lang=en');
const first = open(fragment(address));
setUp(first); first.parsed(); settle(); loaded(); settle(2000);
// A 'Next game' link in the game: location.href = '/play-frame/echo-game', another teacher's game, same frame.
const echo = open('');
setUp(echo); echo.parsed(); loaded(); settle(2000);
console.log(JSON.stringify({address, first: [first.sent, first.got.map(m => m.type), first.played],
  echo: [echo.sent, echo.got, echo.played], readies}));
""")
        key = out["address"].rpartition("#classboard=")[2]
        self.assertEqual(out["address"], "/play-frame/cartridge-test-game?lang=en#classboard=" + key)
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        sent, got, played = out["first"]
        self.assertEqual(sent[0], {"type": "hello", "accepts": [1], "board": key, "classboard": 1}, "the hello carries the key")
        self.assertEqual((got, played), (["cartridge"], [["My body", True, "sheet"]]))
        sent, got, played = out["echo"]
        self.assertEqual(sent[0]["board"], "", "a link to another page carries no key")
        self.assertEqual(got, [{"classboard": 1, "type": "none", "session": {"mode": "sheet", "ui": "en"}}],
                         "the other game never receives the cartridge")
        self.assertEqual(played, [["Fruit", True, "sheet"]], "and plays its own words at once")
        self.assertEqual(out["readies"], [{"fits": True, "own": False}, {"fits": True, "own": True}])

    def test_a_reload_keeps_the_cartridge_and_a_wrong_key_gets_none(self):
        out = run(r"""
const link = attach(BODY), hash = fragment(link.address('/play-frame/cartridge-test-game'));
const first = open(hash);
setUp(first); first.parsed(); loaded(); settle(2000);
// 'Play again' by location.reload(): the same address, fragment and all. In this test the frame's load event
// comes before the board reads each hello (in the test above it comes after the 'ready').
const again = open(hash);
setUp(again); again.parsed(); loaded(); settle(2000);
// A game that adds its own part after the key (#classboard=…&level=2) keeps it on a reload too.
const level = open(hash + '&level=2');
setUp(level); level.parsed(); loaded(); settle(2000);
const wrong = open('#classboard=' + (hash.charAt(12) === '0' ? '1' : '0') + hash.slice(13));
setUp(wrong); wrong.parsed(); loaded(); settle(2000);
const longer = open(hash + '0');
setUp(longer); longer.parsed(); loaded(); settle(2000);
console.log(JSON.stringify({pages: [first, again, level, wrong, longer].map(p => [p.got.map(m => m.type), p.played]), readies}));
""")
        cartridge, none = [["cartridge"], [["My body", True, "sheet"]]], [["none"], [["Fruit", True, "sheet"]]]
        self.assertEqual(out["pages"], [cartridge, cartridge, cartridge, none, none],
                         "first, reload, reload with the game's own part added, a wrong key, a key one digit longer")
        self.assertEqual(len(out["readies"]), 5)

    def test_address_replaces_any_fragment(self):
        out = run(r"""
const a = attach(BODY), b = attach(null);
console.log(JSON.stringify({plain: a.address('/play-frame/x?lang=en'), twice: a.address('/play-frame/x?lang=en'),
  fragment: a.address('/player-preview/x/abc?lang=en#level-2'), two: a.address('https://player.example/play-frame/x#a#b'),
  empty: a.address(''), missing: a.address(null), other: b.address('/play-frame/x')}));
""")
        key = out["plain"].rpartition("#classboard=")[2]
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(out["plain"], out["twice"], "one key for the link")
        self.assertEqual(out["fragment"], "/player-preview/x/abc?lang=en#classboard=" + key)
        self.assertEqual(out["two"], "https://player.example/play-frame/x#classboard=" + key)
        self.assertEqual((out["empty"], out["missing"]), ("", ""), "no address, nothing to add a key to")
        self.assertNotEqual(out["other"].rpartition("#classboard=")[2], key, "every link has its own key")


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class HelperTests(unittest.TestCase):
    def test_late_setup_in_its_own_tab_plays_its_own_words(self):
        out = run(r"""
const tab = open('', {framed: false});
tab.parsed(); settle(2000);
// The game sets itself up late (after a menu, or on window.onload): its words and functions still meet.
tab.api.fallback = FRUIT;
tab.api.onCartridge((cartridge, session, fromBoard) => { tab.played.push([cartridge.title, fromBoard]); });
tab.api.onCartridge(cartridge => { tab.played.push(['second', cartridge.title]); });
console.log(JSON.stringify({played: tab.played, sent: tab.sent, playing: tab.api.cartridge.title,
  others: tab.api.others(FRUIT.cards[0], 3).map(c => c.word).sort()}));
""")
        self.assertEqual(out["played"], [["Fruit", False], ["second", "Fruit"]], "no TypeError: its own words, not null")
        self.assertEqual(out["sent"], [], "nothing is said to anyone")
        self.assertEqual((out["playing"], out["others"]), ("Fruit", ["banana", "grapes", "pear"]))

    def test_late_setup_in_a_frame_that_refuses_plays_its_own_words_and_says_so(self):
        out = run(r"""
const link = attach(BODY), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
page.parsed(); settle(); loaded(); settle(2000);
const before = readies.slice();
page.api.fallback = FRUIT;
page.api.onCartridge((cartridge, session, fromBoard) => {
  page.played.push([cartridge.title, fromBoard]);
  if (cartridge.title !== 'Fruit') return 'pictures';
});
settle(100);
console.log(JSON.stringify({before, readies, played: page.played, sent: types(page), playing: page.api.cartridge.title}));
""")
        self.assertEqual(out["before"], [], "the cartridge came, but nothing had started: nothing said yet")
        self.assertEqual(out["played"], [["My body", True], ["Fruit", True]], "refused, then its own words")
        self.assertEqual(out["readies"], [{"fits": False, "missing": "pictures"}])
        self.assertEqual((out["sent"], out["playing"]), (["hello", "ready"], "Fruit"))

    def test_late_setup_after_none_plays_its_own_words(self):
        out = run(r"""
const link = attach(null), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
page.parsed(); settle(); loaded(); settle(2000);
const before = readies.slice();
setUp(page);
settle(100);
console.log(JSON.stringify({before, readies, played: page.played, sent: types(page)}));
""")
        self.assertEqual(out["before"], [], "the board said none, but nothing had started yet")
        self.assertEqual(out["played"], [["Fruit", True, "sheet"]], "its own words, not null")
        self.assertEqual((out["readies"], out["sent"]), ([{"fits": True, "own": True}], ["hello", "ready"]))

    def test_a_later_refusal_corrects_the_board_once(self):
        out = run(r"""
const link = attach(BODY), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
const log = [];
page.api.fallback = FRUIT;
page.api.onCartridge(cartridge => { log.push('early ' + cartridge.title); });
// The frame's load event comes between the first 'ready' and the late part's correction.
page.parsed(); settle(); loaded(); settle(2000);
const first = readies.slice();
page.api.onCartridge(cartridge => { log.push('late ' + cartridge.title); if (cartridge.title !== 'Fruit') return 'gaps'; });
settle(100);
// Later still, a part that refuses everything: it gets the game's own words, and there is nothing more to say.
page.api.onCartridge(cartridge => { log.push('last ' + cartridge.title); return 'cards'; });
settle(100);
console.log(JSON.stringify({first, readies, log, sent: types(page)}));
""")
        self.assertEqual(out["first"], [{"fits": True, "own": False}])
        self.assertEqual(out["log"], ["early My body", "late My body", "early Fruit", "late Fruit", "last Fruit"],
                         "every function starts again with the game's own words")
        self.assertEqual(out["readies"], [{"fits": True, "own": False}, {"fits": False, "missing": "gaps"}])
        self.assertEqual(out["sent"], ["hello", "ready", "ready"])

    def test_the_first_answer_is_kept_and_hellos_stop(self):
        out = run(r"""
const link = attach(BODY), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
setUp(page); page.parsed(); settle(5000);
// Later answers (a stray second answer, or anything after the first) change nothing.
page.hear({classboard: 1, type: 'none', session: {mode: 'page'}});
page.hear({classboard: 1, type: 'cartridge', cartridge: FRUIT, session: {mode: 'page'}});
settle(100);
// Nobody answers a game framed somewhere else: five hellos, then its own words; a late answer is not heard.
link.detach();
const away = open('#classboard=' + 'a'.repeat(32));
setUp(away); away.parsed(); settle(5000);
away.hear({classboard: 1, type: 'cartridge', cartridge: BODY, session: {mode: 'sheet'}});
settle(100);
console.log(JSON.stringify({sent: types(page), played: page.played, away: [types(away), away.played, away.api.fromBoard]}));
""")
        self.assertEqual(out["sent"], ["hello", "ready"], "one hello, answered")
        self.assertEqual(out["played"], [["My body", True, "sheet"]])
        self.assertEqual(out["away"], [["hello"] * 5, [["Fruit", False, ""]], False])


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class ReadyTests(unittest.TestCase):
    def test_ready_before_an_answer_is_not_heard(self):
        out = run(r"""
const link = attach(BODY), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
page.say({classboard: 1, type: 'ready', fits: false, missing: 'cards'});
settle(100);
const early = readies.slice();
setUp(page); page.parsed(); loaded(); settle(2000);
console.log(JSON.stringify({early, readies}));
""")
        self.assertEqual(out["early"], [], "a game can't say 'couldn't use it' before it was given anything")
        self.assertEqual(out["readies"], [{"fits": True, "own": False}])

    def test_a_game_that_keeps_saying_it_could_not_use_the_cartridge_is_heard_once(self):
        out = run(r"""
const link = attach(BODY), page = open(fragment(link.address('/play-frame/cartridge-test-game')));
// Without the helper: one hello, then "couldn't use it" every 40 ms for 20 seconds.
page.say({classboard: 1, type: 'hello', accepts: [1], board: fragment(link.address('x')).slice(12)});
settle(10);
for (let i = 0; i < 500; i++) { page.say({classboard: 1, type: 'ready', fits: false, missing: 'cards'}); settle(40); }
console.log(JSON.stringify({got: page.got.map(m => m.type), readies}));
""")
        self.assertEqual(out["got"], ["cartridge"])
        self.assertEqual(out["readies"], [{"fits": False, "missing": "cards"}], "the teacher's notice shows once, not for 20 s")

    def test_ready_is_heard_at_most_once_per_answer_and_one_correction(self):
        out = run(r"""
const link = attach(BODY), key = fragment(link.address('x')).slice(12);
const hello = {classboard: 1, type: 'hello', accepts: [1], board: key};
const page = open('#classboard=' + key);
for (let i = 0; i < 10; i++) page.say(hello);
settle(10);
for (let i = 0; i < 40; i++) { page.say({classboard: 1, type: 'ready', fits: i % 2 === 0}); settle(40); }
const firstLoad = [page.got.length, readies.length];
// The game reloads: before its hello is answered nothing it says is heard; after, one 'ready' for the one answer.
const again = open('#classboard=' + key);
loaded();
for (let i = 0; i < 5; i++) { again.say({classboard: 1, type: 'ready', fits: false}); settle(40); }
const beforeHello = readies.length;
again.say(hello); settle(10);
for (let i = 0; i < 5; i++) { again.say({classboard: 1, type: 'ready', fits: false, missing: 'gaps'}); settle(40); }
console.log(JSON.stringify({firstLoad, beforeHello, readies, again: again.got.length}));
""")
        self.assertEqual(out["firstLoad"], [3, 4], "three answers a page load at most; one 'ready' each, plus one correction")
        self.assertEqual(out["readies"][:4], [{"fits": True, "own": False}, {"fits": False, "missing": ""},
                                              {"fits": True, "own": False}, {"fits": False, "missing": ""}])
        self.assertEqual(out["beforeHello"], 4)
        self.assertEqual((out["again"], out["readies"][4:]), (1, [{"fits": False, "missing": "gaps"}]))


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class FitsTests(unittest.TestCase):
    def test_fits_knows_sentences_with_a_gap(self):
        out = run(r"""
const {fits} = CBGBoardMessages, spec = {cards: 4, pictures: false, meanings: false, sentences: 2, gaps: 2, questions: 1};
console.log(JSON.stringify([
  fits(spec, {cards: 4, sentences: 1, gap_sentences: 1, questions: 1}),
  fits(spec, {cards: 4, sentences: 3, gap_sentences: 1, questions: 1}),
  fits(spec, {cards: 4, sentences: 3, gap_sentences: 2, questions: 0}),
  fits(spec, {cards: 4, sentences: 3, gap_sentences: 2, questions: 1}),
  fits({cards: 4, pictures: true}, {cards: 4, cards_with_emoji: 4}),
  fits({cards: 4, gaps: 1}, {cards: 4, sentences: 5}),
]));
""")
        self.assertEqual(out, [{"kind": "sentences", "count": 2}, {"kind": "gaps", "count": 2}, {"kind": "questions", "count": 1},
                               None, None, {"kind": "gaps", "count": 1}], "sentences, then gaps, then questions")

    def test_the_board_and_the_server_use_the_same_rule(self):
        spec_path = PORTAL / "app/services/cartridge_ready.py"
        spec = importlib.util.spec_from_file_location("cartridge_ready_for_board", spec_path)
        ready = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ready)
        cases = []
        for cards, pictures, meanings, sentences, gaps, questions in itertools.product((0, 4), (False, True), (False, True), (0, 2), (0, 1), (0, 3)):
            need = {"cards": cards, "pictures": pictures, "meanings": meanings, "sentences": sentences, "gaps": gaps, "questions": questions}
            for have in ({"cards": 4, "cards_with_emoji": 3, "cards_with_meaning": 4, "sentences": 2, "gap_sentences": 0, "questions": 3},
                         {"cards": 5, "cards_with_emoji": 5, "cards_with_meaning": 2, "sentences": 1, "gap_sentences": 1, "questions": 2},
                         # Enough with pictures and enough with meanings, too few with both (and an older summary without it).
                         {"cards": 6, "cards_with_emoji": 5, "cards_with_meaning": 5, "cards_with_both": 3, "sentences": 2, "gap_sentences": 1, "questions": 3},
                         {"cards": 6, "cards_with_emoji": 5, "cards_with_meaning": 4, "sentences": 2, "gap_sentences": 1, "questions": 3},
                         {"cards": 3}, {}):
                cases.append([need, have])
        out = run("console.log(JSON.stringify(%s.map(([need, have]) => CBGBoardMessages.fits(need, have))));" % json.dumps(cases))
        self.assertEqual(out, [ready.fits(need, have) for need, have in cases])
        both = {"cards": 6, "cards_with_emoji": 5, "cards_with_meaning": 5, "cards_with_both": 3}
        need = {"cards": 4, "pictures": True, "meanings": True}
        self.assertEqual(ready.fits(need, both), {"kind": "both", "count": 4}, "a game needing both sees only words with both")
        self.assertIsNone(ready.fits({**need, "meanings": False}, both))


if __name__ == "__main__":
    unittest.main()
