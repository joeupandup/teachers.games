"""Board view (the owner's proposal, 7 Nov 2026): one switch turns the site into a classroom display.

The real app.js functions run in Node with small stand-ins for the page, so these tests check behaviour;
the browser gate (scripts/verify_player_browser.mjs: board_view_tiles_keys_and_exit) uses the real switch,
tiles and keys in Chrome.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_home_page import NODE, function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
CSS = (REVIVAL / "styles.css").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")

PAGE = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
const A = (key, params = {}) => `data-a="${esc(key)}" aria-label="${esc(text(key, params))}"`;
const TOP_SUBJECTS = ['English / ESL', 'Mathematics', 'Phonics', 'Vocabulary', 'Mandarin'];
let boardView = false, wide = true, touch = 0, coarse = false, offered = '', onMain = false;
globalThis.matchMedia = query => ({matches: query.includes('min-width:1280px') || query.includes('min-width:1024px') ? wide : query.includes('coarse') ? coarse : false});
globalThis.navigator = {maxTouchPoints: 0};
Object.defineProperty(globalThis.navigator, 'maxTouchPoints', {get: () => touch});
const readPref = (key, fallback) => key === 'board-offer' ? offered : fallback;
const todaysGame = games => games[0] || null;
const todayBoard = g => g ? `<div class="today-board" data-slug="${esc(g.slug)}"></div>` : '';
const card = g => `<article class="gcard" data-slug="${esc(g.slug)}">${esc(g.title)}</article>`;
"""


def node(names, body):
    script = PAGE + "\n".join(function_source(name) for name in names) + "\n" + body
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class BoardViewTests(unittest.TestCase):
    def test_the_switch_and_the_way_back_are_in_the_bar(self):
        out = node(["boardSwitch"], "console.log(JSON.stringify(boardSwitch()));")
        self.assertIn('<button type="button" class="board-view-switch" data-action="board-view-toggle" aria-pressed="false" '
                      'data-a="Board view" aria-label="Board view"><i data-icon="board"></i></button>', out)
        self.assertIn('<button type="button" class="board-view-exit" data-action="board-view-exit"><i data-icon="close"></i>'
                      '<span data-t="Exit board view">Exit board view</span></button>', out)
        self.assertIn("${icon('search')}</button>${teamsMenu()}${boardSwitch()}", function_source("shell"))
        self.assertNotIn("board-view\"", out.replace("board-view-", ""), "never the Ready view's own action name")
        self.assertEqual(node(["boardSwitch"], "onMain = true; console.log(JSON.stringify(boardSwitch()));"), "",
                         "the main site plays nothing itself, so it has no board view")
        self.assertIn("let boardView=!onMain&&readPref('board-view','')==='1';", APP_JS)
        self.assertIn("if(!cfg.nativeHeader&&document.body.dataset.view==='home')await render();", function_source("setBoardView"),
                      "switching never redraws a form someone is filling in")

    def test_it_is_only_ever_offered_on_large_touch_screens_and_only_once(self):
        out = node(["boardOffer"], """const seen = [];
            seen.push(boardOffer());                       // a large screen without touch
            touch = 10; seen.push(boardOffer());           // a large touch screen
            offered = '1'; seen.push(boardOffer());        // answered before
            offered = ''; wide = false; seen.push(boardOffer());  // a phone or a small window
            wide = true; coarse = true; touch = 0; seen.push(boardOffer());
            boardView = true; seen.push(boardOffer());     // already on
            console.log(JSON.stringify(seen));""")
        self.assertEqual(out[0], "")
        self.assertIn('<span data-t="Showing this on a classroom board?">', out[1])
        self.assertIn('data-action="board-view-on"', out[1])
        self.assertIn('data-action="board-offer-later"', out[1])
        self.assertEqual(out[2:4], ["", ""])
        self.assertIn("board-offer", out[4], "a coarse pointer counts as touch too")
        self.assertEqual(out[5], "")
        set_view = function_source("setBoardView")
        self.assertIn("savePref('board-offer','1')", set_view, "turning it on or off answers the question")
        self.assertNotIn("setBoardView(true)", APP_JS.replace("case 'board-view-on':await setBoardView(true);break;", ""),
                         "nothing switches it on by itself")

    def test_the_board_home_is_subject_tabs_then_todays_game_and_big_tiles(self):
        out = node(["boardTiles", "boardHome"], """const games = Array.from({length: 30}, (_, i) => ({slug: 'g' + i, title: 'Game <' + i + '>'}));
            console.log(JSON.stringify({home: boardHome(games), empty: boardTiles([])}));""")
        home = out["home"]
        self.assertTrue(home.startswith('<section class="board-home"><div class="wrap"><div class="board-tabs" role="group" data-a="Subject" aria-label="Subject">'), home[:200])
        tabs = home[:home.index('<div class="board-grid">')]
        self.assertEqual(tabs.count('class="board-tab"'), 6)
        self.assertIn('data-board-subject="" aria-pressed="true"><span data-t="All subjects">', tabs)
        self.assertIn('data-board-subject="Phonics" aria-pressed="false"', tabs)
        grid = home[home.index('<div class="board-grid">'):]
        self.assertTrue(grid.startswith('<div class="board-grid"><div class="today-board" data-slug="g0"></div><div class="board-tiles" data-board-tiles>'))
        self.assertEqual(grid.count('<article class="gcard"'), 24, "at most 24 tiles")
        self.assertIn("Game &lt;3&gt;", grid)
        self.assertEqual(out["empty"], '<p class="board-empty"><span data-t="No games found">No games found</span></p>')
        home_src = function_source("home")
        self.assertIn("if(boardWide())return boardHome(games);", home_src)
        self.assertLess(home_src.index("spinPool=spinCandidates("), home_src.index("if(boardWide())return boardHome(games);"),
                        "Spin and Ready for class work on the board home too")
        self.assertIn("return `${boardOffer()}${homeBand(", home_src)

    def test_a_subject_tab_loads_its_games_and_ignores_a_late_answer(self):
        subject = function_source("boardSubject")
        self.assertIn("const run=++boardSubjectRun", subject)
        self.assertIn("if(run!==boardSubjectRun||!tiles.isConnected)return;", subject)
        self.assertIn("api('catalogue?sort=newest'+(subject?'&subject='+encodeURIComponent(subject):''))", subject)

    def test_tiles_play_at_once_and_keys_walk_them(self):
        click = APP_JS[APP_JS.index("// On the board, a game's picture or title plays it at once"):APP_JS.index("if(target.matches('a[data-nav]')")]
        self.assertIn("if(boardWide()&&target.matches('.gcard a.thumb,.gcard h3 a')", click)
        self.assertIn("querySelector('button[data-action=\"quickplay\"]');if(play){event.preventDefault();play.click();"
                      "quickReturn=target.closest('.gcard').querySelector('a.thumb');return;}", click,
                      "a game on its creator's site has no ▶ and keeps its page; focus comes back to the tile")
        keys = APP_JS[APP_JS.index("// Board view: arrow keys and presentation clickers"):APP_JS.index("(async()=>{try{await refreshState();")]
        self.assertIn("{ArrowRight:'next',PageDown:'next',ArrowLeft:'prev',PageUp:'prev',ArrowDown:'down',ArrowUp:'up'}", keys)
        self.assertIn("if(!['home','games'].includes(document.body.dataset.view)", keys,
                      "only pages made of tiles: a game page and the lesson player keep their keys")
        self.assertIn("$$('#main .board-grid>.today-board .btn-primary')", keys, "today's game is the first stop")
        self.assertIn("matchMedia('(min-width:1024px)').addEventListener?.('change'", APP_JS, "crossing 1024 px redraws the home page")
        self.assertIn("input,textarea,select,[contenteditable],details[open],.quickplay,.top-suggest,[role=\"dialog\"]", keys)
        self.assertIn("matchMedia('(min-width:1024px)').matches", function_source("boardWide"), "phones keep the desk layout")

    def test_grown_up_things_leave_the_board(self):
        block = CSS[CSS.index("/* Board view (the owner's proposal"):]
        wide = block[block.index("@media(min-width:1024px){"):]
        for selector in ("[data-board-view] #header .top-doors .door:not(:first-child)", "[data-board-view] #header .header-publish",
                         "[data-board-view] #header .account-menu", "[data-board-view] #footer", "[data-board-view] .agent-search-soon",
                         "[data-board-view] .game-info>:not(h1)", "[data-board-view] .player-actions>:not(.bag-add-page)",
                         "[data-board-view] .comments-panel", "[data-board-view] .game-detail-lower"):
            self.assertIn(selector, wide)
        self.assertIn(".board-view-switch,.board-view-exit{display:none}", block, "below 1024 px there is no switch")
        self.assertIn("[data-board-view] .gcard.compact .card-body h3{margin:0;font-size:clamp(18px,6.6cqi,40px)", wide,
                      "titles sized from the tile, small shelf cards too")
        self.assertIn("overflow-wrap:anywhere", wide[wide.index("[data-board-view] .gcard.compact .card-body h3{"):], "long titles wrap")
        self.assertIn("display:inline;-webkit-line-clamp:unset;overflow:visible", wide, "never cut after two lines")
        self.assertIn(".board-grid>.today-board .board-screen{width:100%;max-width:100%;height:auto;aspect-ratio:32/9;min-height:230px}", block,
                      "today's game keeps to its two columns")
        self.assertIn("const blocked=!eligible||boardWide()||", APP_JS, "the share card never pops up on the board")
        boot = (REVIVAL / "boot.js").read_text(encoding="utf-8")
        self.assertIn("document.currentScript.dataset.board !== undefined && localStorage.getItem('cbg-board-view') === '1'", boot)
        page = (PORTAL / "app/templates/revival/page.html").read_text(encoding="utf-8")
        self.assertIn("revival/boot.js') }}\" data-board></script>", page, "set before the page draws, on the app's own pages only")
        base = (PORTAL / "app/templates/base.html").read_text(encoding="utf-8")
        self.assertNotIn("data-board", base, "server-drawn sign-in and settings pages never switch")
        self.assertIn("[data-board-view] .gcard:focus-within{outline:6px solid var(--board-ring);outline-offset:4px}", wide)
        self.assertIn(":root{--board-ring:#b45309}:root[data-theme=dark]{--board-ring:var(--gold)}", block,
                      "a ring with 4.7:1 on the cream page; gold on the dark one")
        for selector in ("[data-board-view] .lesson-player-tools", "[data-board-view] .lesson-ethos", "[data-board-view] .corner-sharing",
                         "[data-board-view] .corner-stats", "[data-board-view] .today-caption .tc-by"):
            self.assertIn(selector, wide, "sharing, notices and merits leave the board")
        self.assertIn("[data-board-view] .gcard .thumb-wrap>.card-add{width:46px", wide, "the shelves' small cards get the big ＋")
        self.assertIn("[data-board-view] .board-grid>.today-board.show-ready .ready-view{position:relative;inset:auto;container-type:inline-size}", wide,
                      "Ready for class grows the board instead of shrinking its pictures")
        short = CSS[CSS.index("@media(min-width:601px) and (max-height:700px){"):]
        self.assertIn(".today-board.show-ready .ready-view{position:relative;inset:auto;container-type:inline-size}", short[:400],
                      "the desk layout on a short screen too")
        close = function_source("closeQuickPlay")
        self.assertIn("const back=quickReturn?.offsetParent?quickReturn:quickReturn?.closest?.('.gcard')?.querySelector('a.thumb');", close,
                      "a hidden ▶ hands focus to its tile, so the clicker keeps its place")
        self.assertIn("minmax(min(360px,100%),1fr)", block, "four tiles across at 1920 px, three at 1280-1366 px")
        top = APP_JS[:APP_JS.index("let language=")]
        self.assertIn("function markBoardView(){if(boardView)document.documentElement.dataset.boardView='';else delete document.documentElement.dataset.boardView;}\nmarkBoardView();", top,
                      "set before anything is drawn (through dataset, which the main site's prerender has too)")

    def test_the_phrases_exist_in_all_ten_languages(self):
        keys = ["Board view", "Exit board view", "Showing this on a classroom board?", "Turn on board view", "Not now"]
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual([key for key in keys if not catalog.get(key)], [], locale)
            if locale != "en":
                self.assertEqual([key for key in keys if catalog[key] == key], [], locale)
        korean = json.loads((REVIVAL / "locales/ko.json").read_text(encoding="utf-8"))
        self.assertIn("칠판", korean["Board view"], "Korean boards are 칠판, as in Play on the board")


if __name__ == "__main__":
    unittest.main()
