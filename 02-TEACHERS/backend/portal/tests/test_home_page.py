"""The home page's one band and one-tap play (6 Nov 2026).

The functions are taken from the real app.js and run in Node with small stand-ins for the page helpers,
so these tests check behaviour, not wording. The real browser checks the sheet itself
(scripts/verify_player_browser.mjs: one_tap_play_full_screen).
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
APP_JS = (PORTAL / "app/static/revival/app.js").read_text(encoding="utf-8")
NODE = shutil.which("node") or "/usr/local/bin/node"
STUBS = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const url = (view, args = {}) => `/${view}/${args.id || ''}`;
let onMain = false;
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
"""


def function_source(name):
    """One top-level function from app.js: a one-line function, or every line up to its closing "}"."""
    match = re.search(r"^(?:async )?function %s\(" % re.escape(name), APP_JS, re.M)
    if not match:
        raise AssertionError(f"function {name} not found in app.js")
    lines = APP_JS[match.start():].split("\n")
    if lines[0].count("{") == lines[0].count("}") and lines[0].rstrip().endswith("}"):
        return lines[0] + "\n"
    body = []
    for line in lines:
        body.append(line)
        if line == "}":
            return "\n".join(body) + "\n"
    raise AssertionError(f"function {name} has no closing line")


def run_node(names, body):
    script = STUBS + "\n".join(function_source(name) for name in names) + "\n" + body
    completed = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class TodaysGameTests(unittest.TestCase):
    def pick(self, games, when):
        return run_node(["todaysGame"], f"""
            Date.now = () => Date.parse({json.dumps(when)});
            console.log(JSON.stringify(todaysGame({json.dumps(games)})?.slug ?? null));""")

    def test_same_game_all_day_whatever_the_order_or_new_games(self):
        games = [{"slug": f"g{n}", "thumbnail": f"/t/{n}.webp", "published_at": "2026-10-01T00:00:00Z"} for n in range(6)]
        morning = self.pick(games, "2026-11-06T00:00:01Z")
        self.assertEqual(self.pick(games, "2026-11-06T23:59:59Z"), morning)
        self.assertEqual(self.pick(list(reversed(games)), "2026-11-06T12:00:00Z"), morning, "the list's order never matters")
        fresh = games + [{"slug": f"new{n}", "thumbnail": "/t/new.webp", "published_at": "2026-11-06T09:00:00Z"} for n in range(20)]
        self.assertEqual(self.pick(fresh, "2026-11-06T18:00:00Z"), morning, "a game published today waits until tomorrow")
        month = {self.pick(games, f"2026-12-{day:02d}T08:00:00Z") for day in range(1, 31)}
        self.assertGreaterEqual(len(month), 4, "the pick changes from day to day")

    def test_games_with_a_picture_come_first_and_none_means_no_board(self):
        games = [{"slug": "plain-1", "thumbnail": ""}, {"slug": "pictured", "thumbnail": "/t/p.webp"},
                 {"slug": "plain-2", "thumbnail": ""}]
        for day in range(1, 8):
            self.assertEqual(self.pick(games, f"2026-11-{day:02d}T12:00:00Z"), "pictured")
        self.assertIn(self.pick([{"slug": "plain", "thumbnail": ""}], "2026-11-06T12:00:00Z"), ("plain",))
        self.assertIsNone(self.pick([], "2026-11-06T12:00:00Z"))


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class PlayButtonTests(unittest.TestCase):
    def render(self, game, cls="card-play", label=""):
        return run_node(["playButton"], f"console.log(JSON.stringify(playButton({json.dumps(game)},"
                                        f"{json.dumps(cls)},{json.dumps(label)})));")

    def test_a_game_on_this_site_plays_at_once_and_says_which_game(self):
        html = self.render({"slug": "moon-phonics", "title": 'Moon "Phonics" <b>'})
        self.assertRegex(html, r'^<button type="button" class="card-play" data-action="quickplay" data-slug="moon-phonics"')
        self.assertIn('data-a="Play {title}"', html)
        self.assertIn('data-ap="{&quot;title&quot;:&quot;Moon \\&quot;Phonics\\&quot; &lt;b&gt;&quot;}"', html)
        self.assertIn('aria-label="Play Moon &quot;Phonics&quot; &lt;b&gt;"', html)
        self.assertNotIn("<b>", html)

    def test_a_game_on_its_creators_website_keeps_its_page(self):
        still = self.render({"slug": "away", "title": "Away", "external": True})
        self.assertEqual(still, '<a data-nav class="card-play" href="/game/away" aria-label="Play Away"><i data-icon="play"></i></a>')
        link = self.render({"slug": "away", "title": "Away", "external": True}, "btn", "Play on the board")
        self.assertTrue(link.startswith('<a data-nav class="btn" href="/game/away"'), link)
        self.assertNotIn("quickplay", link)

    def test_the_main_site_links_to_the_game_page_instead(self):
        out = run_node(["playButton"], """onMain = true;
            console.log(JSON.stringify([playButton({slug:'moon',title:'Moon'},'card-play'),playButton({slug:'moon',title:'Moon'},'btn','Play')]));""")
        self.assertNotIn("quickplay", "".join(out))
        self.assertTrue(out[0].startswith('<span class="card-play is-static"'), out[0])
        self.assertTrue(out[1].startswith('<a data-nav class="btn" href="/game/moon" aria-label="Play Moon">'), out[1])


SPIN_STUBS = """
let state = {user: null};
const creatorAvatar = () => '', cardMaker = () => '', starBadge = () => '', A = (key, params = {}) => `data-a="${esc(key)}"`;
let spinPool = [], bagGames = [], playedGames = [];
const PLAYED_KEY = 'p', knownGames = new Map(), storedList = () => playedGames, storeList = (_, value) => { playedGames = value; };
let nextClassData = null;
const nextClassBlock = () => '';
const lessonUI = {bag: {games: () => bagGames, playUrl: () => '/lessons/play?games=' + bagGames.map(g => g.slug).join(',')}};
"""


def spin_node(body):
    return run_node(["lockedForVisitor", "spinCandidates", "reelTile", "boardCover", "todayCaption", "playButton",
                     "playedSlugs", "gameCover", "readyContent", "readyTile", "readyView", "todayBoard"], SPIN_STUBS + body)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class SpinTests(unittest.TestCase):
    """Spin (the owner's proposal, 7 Nov 2026): the real app.js functions, run in Node."""

    GAMES = [{"slug": "moon", "title": "Moon", "thumbnail": "/t/moon.webp"},
             {"slug": "fruit", "title": "Fruit", "thumbnail": ""},
             {"slug": "moon", "title": "Moon again", "thumbnail": "/t/moon.webp"},
             {"slug": "cup", "title": "Cup", "thumbnail": "/t/cup.webp", "members_only": True},
             {"slug": "draft", "title": "Draft", "status": "draft"},
             {"slug": "away", "title": "Away", "external": True}]

    def test_the_reel_holds_each_playable_game_once(self):
        visitor = spin_node(f"console.log(JSON.stringify(spinCandidates({json.dumps(self.GAMES)}).map(g=>g.slug)));")
        self.assertEqual(visitor, ["moon", "fruit", "away"], "no repeats, no drafts, no game a visitor cannot play")
        teacher = spin_node(f"state.user={{id:1}};console.log(JSON.stringify(spinCandidates({json.dumps(self.GAMES)}).map(g=>g.slug)));")
        self.assertEqual(teacher, ["moon", "fruit", "cup", "away"], "signed-in teachers spin the carousel games too")
        main = spin_node(f"onMain=true;console.log(JSON.stringify(spinCandidates({json.dumps(self.GAMES)}).map(g=>g.slug)));")
        self.assertNotIn("cup", main, "the main site never knows who is signed in, so everyone there is a visitor")

    def test_spin_shows_only_when_there_is_another_game_to_land_on(self):
        out = spin_node("""const g={slug:'moon',title:'Moon',thumbnail:'/t/moon.webp'};
            spinPool=[g];const alone=todayBoard(g);
            // Today's game can sit outside the reel (a visitor's carousel game): one game left would go dead after a tap.
            spinPool=[{slug:'fruit',title:'Fruit',thumbnail:''}];const one=todayBoard(g);
            spinPool=[g,{slug:'fruit',title:'Fruit',thumbnail:''}];const two=todayBoard(g);
            console.log(JSON.stringify({alone,one,two}));""")
        self.assertNotIn("board-spin", out["alone"])
        self.assertNotIn("board-spin", out["one"], "Spin needs two games or more in the reel")
        self.assertIn('<button type="button" class="board-spin" data-action="spin"><i data-icon="shuffle"></i>'
                      '<span data-t="Spin">Spin</span></button>', out["two"])
        self.assertIn('<div class="today-board" data-slug="moon">', out["two"])
        self.assertIn('<p class="sr-only" role="status" data-spin-said></p>', out["two"], "the pick is announced")
        self.assertIn('data-action="quickplay" data-slug="moon"', out["two"])

    def test_a_game_without_a_picture_still_shows_its_title_in_the_reel(self):
        out = spin_node("""console.log(JSON.stringify([reelTile({slug:'a',title:'Moon <b>',thumbnail:'/t/a.webp'}),
            reelTile({slug:'b',title:'Fruit "Fun" <i>',thumbnail:''})]));""")
        self.assertEqual(out[0], '<span class="reel-blank"><i data-icon="board"></i><b>Moon &lt;b&gt;</b><img src="/t/a.webp" data-game-cover alt=""><template></template></span>',
                         "the title sits under the picture, so a slow or missing picture still names the game")
        self.assertEqual(out[1], '<span class="reel-blank"><i data-icon="board"></i><b>Fruit &quot;Fun&quot; &lt;i&gt;</b></span>')

    def test_the_spin_is_fair_quiet_and_keeps_focus(self):
        spin = function_source("spinBoard")
        self.assertIn("crypto.getRandomValues", APP_JS[APP_JS.index("const pickAt="):APP_JS.index("async function spinBoard(")])
        self.assertIn("const pick=pool[pickAt(pool.length)];", spin)
        self.assertIn("spinPool.filter(g=>g.slug!==board?.dataset.slug)", spin, "it always lands on another game")
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)').matches", spin, "no reel for reduced motion")
        self.assertIn("button.setAttribute('aria-disabled','true')", spin, "a disabled button would drop focus")
        for call in ("fetch(", "api(", "publicApi(", "recordActivity(", "sendBeacon"):
            self.assertNotIn(call, spin + function_source("showSpinPick"), "nothing is sent to the server")
        # Few, calm frames (WCAG 2.3.1), and a stop that follows a resize mid-spin.
        self.assertIn("const frames=Array.from({length:6},()=>pool[pickAt(pool.length)]).concat(pick);", spin)
        self.assertIn("easing:'cubic-bezier(.3,.3,.2,1)'", spin)
        self.assertIn("translateY(-${(frames.length-1)*100}%)", spin)
        self.assertIn("T('Picked by the class: {title}',{title:g.title})", function_source("showSpinPick"),
                      "one phrase with each language's own punctuation, kept in the page's language")
        home = APP_JS[APP_JS.index("async function home(){"):APP_JS.index("<section class=\"section home-games\">", APP_JS.index("async function home(){"))]
        self.assertIn("spinPool=spinCandidates([...games,...(chart?.games||[])]);", home)
        self.assertLess(home.index("spinPool=spinCandidates("), home.index("todayBoard(todaysGame(games),false)"))
        css = (PORTAL / "app/static/revival/styles.css").read_text(encoding="utf-8")
        self.assertIn("@media(prefers-reduced-motion:reduce){.board-spin{transition:none}.board-flash,.board-flash .ico{animation:none;opacity:0}}", css)
        self.assertIn("@media(max-width:600px){.board-buttons{top:8px;right:8px;max-width:calc(100% - 16px)}.board-reel,.board-flash{bottom:auto;aspect-ratio:16/9}}", css,
                      "on phones the reel covers the picture, not the caption under it")
        self.assertIn(".today-board.is-spinning .today-label,.today-board.is-spinning .today-caption{visibility:hidden}", css,
                      "the old caption leaves the tab order while the reel turns")
        self.assertIn("text-decoration:none;white-space:normal;overflow-wrap:anywhere}", css, "a long title wraps on the board")

    def test_a_fragment_link_never_redraws_the_page(self):
        # Skip to content (#main) used to draw the page again, losing the class's Spin pick.
        # A game that lies over the page has its own address (3.5.3). Going on to it draws nothing either.
        self.assertIn("window.addEventListener('popstate',()=>{if(!history.state?.cbgPlay&&location.pathname+location.search!==renderedAt)render();});", APP_JS)
        self.assertIn("renderedAt=location.pathname+location.search;", function_source("render"))
        self.assertLess(APP_JS.index("let renderedAt='';"), APP_JS.index("(async()=>{try{await refreshState();"),
                        "set up before the first page is drawn")

    def test_the_spin_phrases_exist_in_all_ten_languages(self):
        bundle = (PORTAL / "app/static/revival/i18n-complete.js").read_text(encoding="utf-8")
        for locale in ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans"):
            catalog = json.loads((PORTAL / "app/static/revival/locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in ("Spin", "Picked by the class", "Picked by the class: {title}"):
                value = catalog.get(key)
                self.assertTrue(value, f"{locale}: {key}")
                if locale != "en":
                    self.assertNotEqual(value, key, f"{locale}: {key}")
                self.assertIn(json.dumps(value, ensure_ascii=False, separators=(",", ":")), bundle, f"{locale}: {key}")
                if key.endswith("{title}"):
                    self.assertIn("{title}", value)
        for locale, colon in (("zh-TW", "："), ("zh-Hans", "："), ("ja", "：")):
            catalog = json.loads((PORTAL / "app/static/revival/locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertIn(colon + "{title}", catalog["Picked by the class: {title}"], locale)


class HomeMarkupTests(unittest.TestCase):
    def test_home_has_one_band_and_no_second_search(self):
        home = APP_JS[APP_JS.index("async function home(){"):APP_JS.index('<section class="section section-alt">', APP_JS.index("async function home(){"))]
        # The v2.2.2.0 order, which the owner asked to keep (22 Nov 2026): one welcome line, today's game beside
        # Popular now, the quick starts, then the wall of games. The door to full curricula follows the wall.
        self.assertIn("${homeBand()}", home)
        self.assertIn("todayBoard(todaysGame(games),false)", home)
        self.assertIn("popularChart(chart,true)", home)
        self.assertLess(home.index("popularChart(chart,true)"), home.index("quickStarts(moments?.moments)"))
        self.assertLess(home.index("quickStarts(moments?.moments)"), home.index('class="section home-games"'))
        self.assertLess(home.index('class="section home-games"'), home.index("homeResources()"))
        band = function_source("homeBand")
        self.assertIn("T('Classroom games made by teachers')", band)
        self.assertIn('class="band-chips"', band)
        self.assertNotIn("btn", band, "the welcome line holds no buttons: search, the menus and the post button sit in the top bar")
        self.assertNotIn("searchBox(", band)
        self.assertNotIn("homeHero", APP_JS)

    def test_popular_now_shows_a_few_big_pictures_and_the_games_page_keeps_the_whole_chart(self):
        # Owner, 22 Nov 2026 (decision D90): the popular games were "way too small ... they have to be bigger";
        # "you can have just their description and their screens shown"; a few of them, "3, 4, 5, whatever. But
        # not ... 20". The home page shows six at most, in whole rows: each with its place, its picture, its
        # title, what it is about and its play starts. The whole top ten, with how the chart works, is one tap
        # away on the Games page.
        chart = function_source("popularChart")
        tiles, ranking = chart.split(" const rows=games.map(", 1)
        self.assertIn("if(compact){", tiles)
        self.assertIn("games.slice(0,6).map(", tiles)
        self.assertIn('<ol class="pop-grid" data-fit-rows="3"', tiles)
        for part in ('<div class="pop-shot">', "gameCover(g,'pop-cover'", '<span class="pop-rank" aria-hidden="true">${n+1}</span>',
                     "playButton(g,'pop-play')", '<div class="pop-text"><a class="pop-title" ${press}>',
                     '<p class="pop-about">${esc(g.summary)}</p>', '<small class="pop-starts">'):
            self.assertIn(part, tiles)
        self.assertIn("""href="${esc(url('games',{sort:'popular'})+'#popular-title')}">${T('Top 10 · last 7 days')}""", tiles)
        self.assertNotIn("How the chart works", tiles)
        self.assertNotIn(".slice(", ranking, "the Games page lists the whole top ten")
        self.assertIn("T('How the chart works')", ranking)
        fit = function_source("fitRows")
        self.assertIn("$$('.gcard,.pop-tile',grid)", fit)
        self.assertIn("if(style.overflowY==='hidden')while(rows>1&&grid.scrollHeight>grid.clientHeight+1){rows--;show();}", fit,
                      "a row the panel would cut is left out")
        look = (PORTAL / "app/static/revival/teachers-look.css").read_text(encoding="utf-8")
        popular = look[look.index("/* Popular now beside today's game"):look.index("/* Laurels (owner, 24 Nov 2026")]
        self.assertIn(".popular-chart.chart-tiles { container: popular / inline-size; }", popular)
        self.assertIn("grid-template-columns: min(42%, 160px) minmax(0, 1fr);", popular, "a row: the picture, then the words")
        self.assertIn("@container popular (min-width: 520px) {\n  .pop-grid { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));",
                      popular, "a wide panel: pictures side by side")
        title = popular[popular.index(".pop-title {"):popular.index(".pop-title:hover")]
        self.assertNotIn("line-clamp", title, "a game's name is never cut")
        self.assertNotIn("overflow: hidden", title)
        self.assertIn("-webkit-line-clamp: 2;", popular[popular.index(".pop-about {"):popular.index(".pop-starts {")])
        self.assertNotRegex(popular, r"\.pop-about\s*\{[^}]*display:\s*none", "the description shows at every size")
        styles = (PORTAL / "app/static/revival/styles.css").read_text(encoding="utf-8")
        self.assertIn(".popular-chart.chart-band{padding:12px 12px 8px;border-radius:18px;height:calc(var(--today-h) + 26px);", styles)

    def test_cards_offer_one_tap_play_beside_the_picture_link(self):
        card = function_source("card")
        # The ▶ and the link to the game's window in the Game Well (3.5) sit beside the picture link. A members-only
        # game's "Free for teachers" badge follows them inside the same picture box (tests/test_members_only.py runs both).
        self.assertIn("</a>${preview?'':playButton(g,'card-play')+(onMain||(g.status&&g.status!=='published')?'':bagButton(g))+(wellUI?.cardLink(g)||'')}${g.members_only&&!state.user?", card)
        self.assertIn("${T('Free for teachers')}</span>`:''}</div><div class=\"card-body\">", card)
        self.assertNotIn('<span class="card-play">', card)

    def test_the_sheet_asks_for_full_screen_before_loading_and_cleans_up(self):
        quick = function_source("quickPlay")
        self.assertLess(quick.index("requestFullscreen"), quick.index("await api('game/'"))
        # The game's details come first: a game that only plays on its creator's site never has its play page opened here.
        self.assertLess(quick.index("if(playsElsewhere(game)){closeQuickPlay();location.assign("), quick.index("/play?lang="))
        self.assertIn("const frame=gameFrame(source,game.title);", quick)
        self.assertIn("if(!sheet.isConnected)return;closeQuickPlay();", quick)
        close = function_source("closeQuickPlay")
        self.assertIn("document.exitFullscreen()", close)
        self.assertIn("if(back?.isConnected&&back.offsetParent)back.focus();", close, "focus goes back to what opened the game")


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class GameBoxTests(unittest.TestCase):
    """D101: the frames the page scripts build copy the play page's frame box, and only two boxes can come out: the
    forms box for a game on our servers, or the stricter one for anything else, whatever the page says."""
    HOSTED = "allow-scripts allow-pointer-lock allow-forms"
    OTHER = "allow-scripts allow-pointer-lock"
    SAYS = [HOSTED, OTHER, "allow-scripts allow-same-origin", HOSTED + " allow-same-origin",
            "allow-forms allow-scripts allow-pointer-lock", "", None]

    def choose(self, lines, expression):
        script = "\n".join(lines) + f"""
            const chosen = {json.dumps(self.SAYS)}.map(says => {{
              const source = {{getAttribute: name => name === 'sandbox' ? says : null}};
              return {expression};
            }});
            console.log(JSON.stringify(chosen));"""
        completed = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_only_two_boxes_can_come_out(self):
        expected = [self.HOSTED] + [self.OTHER] * (len(self.SAYS) - 1)
        lines = [line for line in APP_JS.splitlines() if line.startswith(("const HOSTED_BOX=", "const gameBox="))]
        self.assertEqual(len(lines), 2)
        self.assertEqual(self.choose(lines, "gameBox(source)"), expected)
        # One function makes the frame for quick play and for the game page (3.5.3). Only a page of ours that holds a game
        # of another website in its own closed frame (/games/<slug>/inside) comes without a box.
        self.assertEqual(APP_JS.count("if(!inside)frame.sandbox=gameBox(source);"), 1)
        self.assertEqual(APP_JS.count("frame.sandbox="), 1)
        self.assertEqual(APP_JS.count("const frame=gameFrame(source,game.title);"), 2, "quick play and the game page")
        for name in ("carousel.js", "lessons.js"):
            with self.subTest(script=name):
                source = (PORTAL / "app/static/revival" / name).read_text(encoding="utf-8")
                constants = [line.strip() for line in source.splitlines() if "const hostedBox = " in line]
                self.assertEqual(len(constants), 1)
                choice = re.findall(r"frame\.sandbox = ([^;]+);", source)
                self.assertEqual(choice, ["source.getAttribute('sandbox') === hostedBox ? hostedBox : otherSiteBox"])
                self.assertEqual(self.choose(constants, choice[0]), expected)


if __name__ == "__main__":
    unittest.main()
