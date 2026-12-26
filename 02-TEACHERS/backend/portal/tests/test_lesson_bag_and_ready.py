"""The lesson bag in the top bar and Ready for class on the board (the owner's proposals, 7 Nov 2026).

Like a shopping cart, ＋ on any game adds it to one lesson bag that the top bar, the game page and the lesson
builder share; Play lesson works from any page. The board on the home page then shows this browser's lesson
and the games played on it as one-tap tiles. The real lessons.js and app.js run in Node with small
stand-ins for the page, so these tests check behaviour; the browser gate presses the real buttons in
Chrome (scripts/verify_player_browser.mjs: home_lesson_bag_and_ready_board).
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
LESSONS_JS = (REVIVAL / "lessons.js").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")

PAGE = r"""
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<i data-icon="${name}"></i>`;
const url = (view, args = {}) => '/' + view + (Object.keys(args).length ? '?' + new URLSearchParams(args) : '');
const text = (key, params = {}) => key.replace(/\{(\w+)\}/g, (m, k) => params[k] ?? m);
const T = (key, params = {}) => `<span data-t="${esc(key)}">${esc(text(key, params))}</span>`;
const A = (key, params = {}) => `data-a="${esc(key)}" aria-label="${esc(text(key, params))}"`;
"""

# The browser the bag lives in: its storage, its events and an empty page.
BROWSER = r"""
const bus = new EventTarget();
globalThis.window = globalThis;
globalThis.addEventListener = bus.addEventListener.bind(bus);
globalThis.dispatchEvent = bus.dispatchEvent.bind(bus);
const store = new Map(Object.entries(SAVED));
globalThis.localStorage = {getItem: key => store.has(key) ? store.get(key) : null, setItem: (key, value) => store.set(key, String(value))};
globalThis.document = {addEventListener() {}, querySelector: () => null, querySelectorAll: () => [], body: {dataset: {}}, activeElement: null};
globalThis.matchMedia = () => ({matches: false, addEventListener() {}});
globalThis.MutationObserver = class { observe() {} disconnect() {} };
let announced = 0;
addEventListener('cbg:lesson-bag', () => { announced += 1; });
const otherTab = (key, value) => { store.set(key, value); const event = new Event('storage'); event.key = key; dispatchEvent(event); };
"""


def node(script):
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def bag_node(body, saved=None):
    lessons = ("const lessons = window.CBGLessons({T, text, esc, icon, url, A, api: async () => ({}), publicApi: async () => ({}),"
               " toast() {}, base: '', ageLabel: value => value, getState: () => ({user: null}), getLanguage: () => 'en',"
               " publicLink: () => '', recordActivity() {}, playGate: () => '', lockedForVisitor: () => false});\n"
               "const bag = lessons.bag;\n")
    return node(PAGE + BROWSER.replace("SAVED", json.dumps(saved or {})) + LESSONS_JS + "\n" + lessons + body)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page scripts")
class LessonBagStoreTests(unittest.TestCase):
    """lessons.js: the one bag every page adds to."""

    def test_plus_adds_and_removes_and_every_change_is_announced(self):
        out = bag_node("""const steps = [bag.toggle({slug:'moon', title:'Moon', display_name:'Ms Lin'}),
            bag.toggle({slug:'cup', title:'Cup', members_only:true})];
            const saved = JSON.parse(localStorage.getItem('cbg-lesson-bag'));
            const both = bag.playUrl();
            steps.push(bag.toggle({slug:'moon', title:'Moon'}));
            console.log(JSON.stringify({steps, saved, both, now:bag.games(), count:bag.count(), has:[bag.has('moon'), bag.has('cup')],
              announced, play:bag.playUrl()}));""")
        self.assertEqual(out["steps"], ["added", "added", "removed"])
        self.assertEqual(out["saved"]["games"], [{"slug": "moon", "title": "Moon", "by": "Ms Lin"},
                                                 {"slug": "cup", "title": "Cup", "by": "", "members_only": True}])
        self.assertEqual(out["both"], "/lesson-play?games=moon%2Ccup&title=My+playlist", "the lesson plays in the bag's order")
        self.assertEqual(out["now"], [{"slug": "cup", "title": "Cup", "by": "", "members_only": True}])
        self.assertEqual((out["count"], out["has"]), (1, [False, True]))
        self.assertEqual(out["announced"], 3, "the top bar and every ＋ redraw after each change")

    def test_a_bad_game_or_a_full_bag_changes_nothing(self):
        out = bag_node("""const bad = [bag.toggle(null), bag.toggle({}), bag.toggle({slug:'Bad Slug', title:'x'}),
              bag.toggle({slug:'../x', title:'x'}), bag.toggle({slug:'a'.repeat(81), title:'x'})];
            const quiet = {announced, stored: localStorage.getItem('cbg-lesson-bag')};
            for (let n = 1; n <= 20; n += 1) bag.toggle({slug:'g' + n, title:'G' + n});
            const full = bag.toggle({slug:'g21', title:'G21'});
            const missing = bag.remove('nope'), removed = bag.remove('g3');
            console.log(JSON.stringify({bad, quiet, full, missing, removed, count:bag.count(), announced, last:bag.games().at(-1).slug}));""")
        self.assertEqual(out["bad"], ["invalid"] * 5)
        self.assertEqual(out["quiet"], {"announced": 0, "stored": None})
        self.assertEqual(out["full"], "full", "a lesson holds up to 20 games")
        self.assertIsNone(out["missing"])
        self.assertEqual(out["removed"], {"slug": "g3", "title": "G3", "by": ""})
        self.assertEqual((out["count"], out["last"]), (19, "g20"))
        self.assertEqual(out["announced"], 21, "twenty additions and one removal; the refusals stay quiet")

    def test_the_bag_hands_out_copies_and_keeps_only_clean_text(self):
        out = bag_node("""bag.toggle({slug:'moon', title:'Line\\u0000one\\nTwo  ' + 'x'.repeat(300), username:'mslin', members_only:'yes'});
            bag.toggle({slug:'fruit', title:'Fruit', members_only:false});
            const copy = bag.games(); copy[0].title = 'changed'; copy.pop();
            console.log(JSON.stringify(bag.games()));""")
        self.assertEqual(len(out), 2, "changing the copy never changes the bag")
        self.assertTrue(out[0]["title"].startswith("Line one Two  xxx"), out[0]["title"])
        self.assertEqual(len(out[0]["title"]), 200)
        self.assertEqual((out[0]["by"], out[0]["members_only"]), ("mslin", True))
        self.assertNotIn("members_only", out[1])

    def test_another_tab_changes_the_bag_and_this_one_follows(self):
        saved = {"cbg-lesson-bag": json.dumps({"title": "Week 3", "games": [
            {"slug": "moon", "title": "Moon"}, {"slug": "BAD", "title": "x"}, {"slug": "fruit", "title": 5}, None]})}
        out = bag_node("""const first = {games:bag.games(), play:bag.playUrl()};
            otherTab('cbg-lesson-bag', JSON.stringify({title:'', games:[{slug:'cup', title:'Cup', members_only:true}]}));
            const after = {games:bag.games(), announced};
            otherTab('cbg-recent-searches', '[]');
            const unrelated = announced;
            otherTab('cbg-lesson-bag', '{not json');
            console.log(JSON.stringify({first, after, unrelated, broken:bag.games(), announced}));""", saved)
        self.assertEqual(out["first"]["games"], [{"slug": "moon", "title": "Moon", "by": ""}], "broken entries are dropped")
        self.assertEqual(out["first"]["play"], "/lesson-play?games=moon&title=Week+3")
        self.assertEqual(out["after"], {"games": [{"slug": "cup", "title": "Cup", "by": "", "members_only": True}], "announced": 1})
        self.assertEqual(out["unrelated"], 1, "other keys are not the bag")
        self.assertEqual((out["broken"], out["announced"]), ([], 2), "a broken bag reads as empty and never throws")


TOP_BAR = r"""
const summary = {dataset: {}, attrs: {}, setAttribute(key, value) { this.attrs[key] = value; }};
const panel = {innerHTML: ''}, said = {textContent: ''};
const badges = [{textContent: '', hidden: true}, {textContent: '', hidden: true}];
const plus = (slug, page) => ({dataset: {slug, gameTitle: slug.toUpperCase()}, attrs: {}, innerHTML: '',
  classList: {contains: name => Boolean(page) && name === 'bag-add-page'},
  setAttribute(key, value) { this.attrs[key] = value; }, removeAttribute(key) { delete this.attrs[key]; }});
const buttons = [plus('moon'), plus('fruit', true)];
const $ = selector => ({'.bag-menu>summary': summary, '[data-bag-panel]': panel, '[data-bag-said]': said})[selector] || null;
const $$ = selector => ({'[data-bag-count]': badges, '[data-action="bag-toggle"]': buttons})[selector] || [];
let bagGames = [], outcome = 'added', toggled = [], toasts = [], flown = [];
const lessonUI = {bag: {games: () => bagGames, has: slug => bagGames.some(game => game.slug === slug), count: () => 3,
  playUrl: () => '/lesson-play?games=' + bagGames.map(game => game.slug).join(','), toggle: game => { toggled.push(game); return outcome; }}};
const toast = message => toasts.push(message), flyToBag = button => flown.push(button.dataset.slug);
"""


def top_bar_node(body):
    names = ("bagMenu", "renderBag", "paintBagButton", "bagButton", "toggleBag")
    return node(PAGE + TOP_BAR + "\n".join(function_source(name) for name in names) + body)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class TopBarBagTests(unittest.TestCase):
    """app.js: the bag in the top bar and the ＋ on cards and the game page."""

    def test_the_top_bar_shows_the_count_the_list_and_play_lesson(self):
        out = top_bar_node("""renderBag();
            const empty = {badges: badges.map(b => ({...b})), label: summary.attrs['aria-label'], key: summary.dataset.a, panel: panel.innerHTML};
            bagGames = [{slug:'moon', title:'Moon <b>'}, {slug:'cup', title:'Cup'}];
            renderBag();
            console.log(JSON.stringify({empty, badges, label: summary.attrs['aria-label'], key: summary.dataset.a,
              params: summary.dataset.ap, panel: panel.innerHTML, buttons, menu: bagMenu()}));""")
        empty = out["empty"]
        self.assertEqual(empty["badges"], [{"textContent": 0, "hidden": True}] * 2)
        self.assertEqual((empty["label"], empty["key"]), ("Your bag", "Your bag"))
        self.assertIn('<p class="bag-empty"><span data-t="Empty for now: press ＋ on any game.">', empty["panel"])
        self.assertIn('href="/lessons"', empty["panel"])
        self.assertNotIn("Play the playlist", empty["panel"])
        self.assertEqual(out["badges"], [{"textContent": 2, "hidden": False}] * 2)
        self.assertEqual((out["label"], out["key"], out["params"]), ("Your bag · 2 games", "Your bag · {count} games", '{"count":2}'))
        panel = out["panel"]
        self.assertIn('<ol class="bag-list"><li><span class="bag-num">1</span><a data-nav href="/game?id=moon">Moon &lt;b&gt;</a>', panel)
        self.assertIn('data-action="bag-remove" data-slug="cup" data-a="Remove {title}" aria-label="Remove Cup"', panel)
        self.assertIn('<a class="btn btn-primary" data-nav href="/lesson-play?games=moon,cup"><i data-icon="play"></i><span data-t="Play the playlist">', panel)
        self.assertNotIn("<b>", panel)
        moon, fruit = out["buttons"]
        self.assertEqual(moon["attrs"]["aria-pressed"], "true")
        self.assertNotIn("aria-label", moon["attrs"], "the ＋ keeps one name; aria-pressed says whether it is in")
        self.assertEqual(moon["innerHTML"], '<i data-icon="check"></i>')
        self.assertEqual(fruit["attrs"]["aria-pressed"], "false")
        self.assertNotIn("aria-label", fruit["attrs"], "the game page's button says it in words")
        self.assertEqual(fruit["innerHTML"], '<i data-icon="plus"></i><span data-t="Add to playlist">Add to playlist</span>')
        menu = out["menu"]
        self.assertTrue(menu.startswith('<details class="bag-menu"><summary data-a="Your bag" aria-label="Your bag">'), menu)
        self.assertIn('<span class="bag-count" data-bag-count hidden>0</span>', menu)
        self.assertTrue(menu.endswith('</details><p class="sr-only" role="status" data-bag-said></p>'),
                        "the announcement sits outside the closed bag, so screen readers hear it")

    def test_plus_says_which_game_and_carries_it(self):
        out = top_bar_node("""bagGames = [{slug:'cup'}];
            console.log(JSON.stringify([bagButton({slug:'moon', title:'Moon "x" <b>', display_name:'Ms <Lin>'}),
              bagButton({slug:'cup', title:'Cup', username:'owner', members_only:true}),
              bagButton({slug:'moon', title:'Moon'}, 'btn btn-outline bag-add-page'),
              bagButton({slug:'cup', title:'Cup'}, 'btn btn-outline bag-add-page')]));""")
        card, held, page, page_held = out
        self.assertEqual(card, '<button type="button" class="card-add" data-action="bag-toggle" data-slug="moon" '
                               'data-game-title="Moon &quot;x&quot; &lt;b&gt;" data-by="Ms &lt;Lin&gt;" aria-pressed="false" '
                               'data-a="Add {title} to your playlist" aria-label="Add Moon &quot;x&quot; &lt;b&gt; to your playlist">'
                               '<i data-icon="plus"></i></button>')
        self.assertNotIn("data-title=", card, "data-title is kept for interface phrases")
        self.assertIn('data-by="owner" data-locked="1" aria-pressed="true" data-a="Add {title} to your playlist"', held,
                      "one name whatever the state")
        self.assertIn('aria-label="Add Cup to your playlist"><i data-icon="check"></i></button>', held)
        self.assertTrue(page.endswith('<i data-icon="plus"></i><span data-t="Add to playlist">Add to playlist</span></button>'), page)
        self.assertNotIn("aria-label", page)
        self.assertNotIn("data-a=", page, "the game page's button is named by its own words")
        self.assertTrue(page_held.endswith('<i data-icon="check"></i><span data-t="In your playlist">In your playlist</span></button>'), page_held)

    def test_pressing_plus_adds_says_so_and_flies_to_the_bag(self):
        out = top_bar_node("""const button = {dataset: {slug:'cup', gameTitle:'Cup', by:'Ms Lin', locked:'1'}};
            toggleBag(button); const added = said.textContent;
            outcome = 'removed'; toggleBag(button); const removed = said.textContent;
            said.textContent = ''; outcome = 'full'; toggleBag(button); outcome = 'invalid'; toggleBag(button);
            console.log(JSON.stringify({toggled, added, removed, after: said.textContent, toasts, flown}));""")
        self.assertEqual(out["toggled"][0], {"slug": "cup", "title": "Cup", "display_name": "Ms Lin", "members_only": True})
        self.assertEqual(out["added"], "Added “Cup”. 3 games in your playlist.")
        self.assertEqual(out["removed"], "Removed “Cup”.")
        self.assertEqual(out["after"], "", "a refusal never claims a change")
        self.assertEqual(out["toasts"], ["A playlist holds up to 20 games."])
        self.assertEqual(out["flown"], ["cup"], "only an addition flies to the bag")

    def test_every_page_carries_the_bag(self):
        self.assertIn("initTopBar();renderBag();", APP_JS)
        self.assertIn("window.addEventListener('cbg:lesson-bag',()=>{renderBag();refreshReady();});", APP_JS)
        self.assertIn("${preview?'':playButton(g,'card-play')+(onMain||(g.status&&g.status!=='published')?'':bagButton(g))+(wellUI?.cardLink(g)||'')}", function_source("card"),
                      "no ＋ on the main site (its own storage) or on a draft")
        self.assertIn("card(g,'preview')", function_source("updateLiveCard"),
                      "the publish form's sample card has nothing to press")
        self.assertIn("},'preview')}</div>", function_source("publishPage"))
        header = (PORTAL / "app/templates/revival/_native_header.html").read_text(encoding="utf-8")
        self.assertIn("data-native-bag-count", header, "the server-drawn pages show the same count")
        native = (REVIVAL / "native.js").read_text(encoding="utf-8")
        self.assertIn("cbg-lesson-bag", native)
        flyer = function_source("flyToBag")
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)').matches", flyer)
        self.assertIn("token.setAttribute('aria-hidden','true')", flyer)


READY = r"""
let bagGames = [], played = [], onMain = false, nextClassData = null;
const nextClassBlock = () => '';
const PLAYED_KEY = 'cbg-played-here', knownGames = new Map();
const storedList = key => key === PLAYED_KEY ? played : [];
const storeList = (key, entries) => { if (key === PLAYED_KEY) played = entries; };
const lessonUI = {bag: {games: () => bagGames, playUrl: () => '/lesson-play?games=' + bagGames.map(game => game.slug).join(',')}};
"""


def ready_node(body):
    names = ("rememberGames", "playedSlugs", "gameCover", "readyContent", "readyTile", "readyView")
    return node(PAGE + READY + "\n".join(function_source(name) for name in names) + body)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class ReadyForClassTests(unittest.TestCase):
    """app.js: the board's lesson and the games played on it, one tap each."""

    def test_nothing_to_show_means_no_ready_view(self):
        out = ready_node("console.log(JSON.stringify(readyView(readyContent(), true)));")
        self.assertEqual(out, "")

    def test_the_lesson_shows_its_pictures_in_order_and_plays_in_order(self):
        out = ready_node("""bagGames = ['moon','fruit','cup','sun','rain','wind'].map(slug => ({slug, title: slug + ' <b>'}));
            rememberGames([{slug:'moon', thumbnail:'/t/moon.webp', title:'Moon'}, {slug:'nope'}, null]);
            const ready = readyContent();
            console.log(JSON.stringify({first: ready.lesson[0], view: readyView(ready, false)}));""")
        self.assertEqual(out["first"], {"slug": "moon", "title": "Moon", "thumbnail": "/t/moon.webp"},
                         "a picture from the games already on the page")
        view = out["view"]
        self.assertIn('<span data-t="Your playlist · {count} games">Your playlist · 6 games</span>', view)
        self.assertEqual(view.count('class="ready-thumb"'), 4, "four pictures, then a count")
        self.assertIn('<span class="ready-more" aria-hidden="true">+2</span><span class="sr-only"><span data-t="{count} more games">2 more games</span></span>', view,
                      "the count is said in words")
        self.assertIn('<img src="/t/moon.webp" data-game-cover alt="Moon" loading="lazy">', view, "each picture is named")
        self.assertIn('<em aria-hidden="true">1</em>', view)
        self.assertIn('<span class="ready-thumb" title="fruit &lt;b&gt;"><span class="reel-blank"><i data-icon="board"></i><b>fruit &lt;b&gt;</b></span><em aria-hidden="true">2</em>', view)
        self.assertIn('<a class="btn btn-primary" data-nav href="/lesson-play?games=moon,fruit,cup,sun,rain,wind">', view)
        self.assertNotIn('data-view="today"', view, "no way back to a game the board does not have")
        self.assertNotIn("<b>moon", view)

    def test_games_played_here_are_one_tap_and_checked(self):
        out = ready_node("""played = [{slug:'moon', title:'Old title', thumbnail:'https://example.test/old.webp'},
              {slug:'Bad slug'}, null, {slug:'cup'}, 'a', 'b', 'c'];
            rememberGames([{slug:'moon', title:'Moon "x"', thumbnail:'/current/moon.webp'},
                           {slug:'cup', title:'Cup', members_only:true}, {slug:'a'}, {slug:'b'}, {slug:'c'}]);
            const ready = readyContent();
            console.log(JSON.stringify({played: ready.played.map(g => g.slug), stored: played, view: readyView(ready, true)}));""")
        self.assertEqual(out["played"], ["moon", "cup", "a", "b"], "only real slugs, at most four")
        self.assertEqual(out["stored"], ["moon", "cup", "a", "b", "c"])
        view = out["view"]
        self.assertIn("/current/moon.webp", view)
        self.assertNotIn("example.test", view)
        self.assertIn('<button type="button" class="ready-thumb" data-action="quickplay" data-slug="moon" '
                      'data-a="Play {title}" aria-label="Play Moon &quot;x&quot;">', view)
        self.assertIn('data-slug="cup" data-locked="1"', view, "a carousel game opens its sign-in card for visitors")
        self.assertIn('aria-label="Play a"', view, "a game without a title is still named")
        self.assertIn('<span data-t="Played on this board">', view)
        self.assertNotIn("Your playlist", view)
        self.assertIn('<button type="button" class="board-switch" data-action="board-view" data-view="today">', view)
        self.assertTrue(view.startswith('<div class="ready-view"><span class="today-label"><i data-icon="board"></i>'
                                        '<span data-t="Ready for class">'), view)

    def test_the_board_switches_views_and_follows_the_bag(self):
        refresh = function_source("refreshReady")
        self.assertIn("if(view)view.outerHTML=readyView(ready,withToday);else if(hasReady)screen.insertAdjacentHTML('beforeend',readyView(ready,withToday));", refresh)
        self.assertIn("data-action=\"board-view\" data-view=\"ready\"", refresh)
        actions = APP_JS[APP_JS.index("case 'board-view':"):APP_JS.index("case 'bag-toggle':")]
        self.assertIn("board.classList.toggle('show-ready',ready)", actions)
        self.assertIn("?.focus()", actions, "focus moves with the view")
        board = function_source("todayBoard")
        self.assertIn("readyView(", board)
        css = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn("container:ready/size", css.replace("container-type:size;container-name:ready", "container:ready/size"))
        self.assertIn("@container ready (min-width:540px)", css, "two columns where the board is wide enough")


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class ReviewFixTests(unittest.TestCase):
    """Fixes from the independent review of goals 7-9 (7 Nov 2026)."""

    def test_the_main_site_offers_no_bag_and_its_board_no_lesson(self):
        shell = function_source("shell")
        self.assertIn("${onMain?'':bagMenu()}", shell, "the main site keeps its own storage, so its bag could never be the portal's")
        out = ready_node("""onMain = true; bagGames = [{slug:'moon', title:'Moon'}];
            console.log(JSON.stringify(readyContent().lesson));""")
        self.assertEqual(out, [])

    def test_a_removed_game_keeps_the_bag_open_and_focus_on_the_next(self):
        start = APP_JS.index("case 'bag-remove':")
        actions = APP_JS[start:APP_JS.index("\n  case ", start)]
        self.assertIn("(left[Math.min(index,left.length-1)]||$('.bag-menu>summary'))?.focus()", actions)
        self.assertIn("document.addEventListener('click',event=>{const path=event.composedPath();$$('header details[open],footer details[open]')"
                      ".forEach(d=>{if(!path.includes(d))d.open=false;});});", APP_JS,
                      "a click on something just redrawn is still a click inside its menu")

    def test_the_board_comes_and_goes_with_the_lesson_without_todays_game(self):
        refresh = function_source("refreshReady")
        self.assertIn("if(!board){const row=$('.home-today .today-row')||$('.board-grid');if(hasReady&&row)row.insertAdjacentHTML('afterbegin',todayBoard(null));return;}", refresh)
        self.assertIn("if(!hasReady&&!withToday){board.remove();return;}", refresh)

    def test_games_that_are_gone_leave_the_bag_and_the_board(self):
        gone = function_source("forgetGone")
        self.assertIn("storeList(PLAYED_KEY,played.filter(slug=>!gone.has(slug)))", gone)
        self.assertIn("lessonUI.bag.remove(slug)", gone)
        self.assertIn("'{count} games are no longer available and were taken out of your bag.'", gone)
        lookup = function_source("fillKnownGames")
        self.assertIn(".slice(0,20);", lookup, "the lesson lookup takes at most 20 games")
        self.assertIn("if(found){rememberGames(found.games);forgetGone(missing.filter(slug=>!knownGames.has(slug)));}", lookup,
                      "a failed lookup forgets nothing")
        quick = function_source("quickPlay")
        self.assertIn("if(error.status===404){forgetGone([slug]);toast('This game is not available.');return;}", quick)
        # The status (and, for the cartridge read, the server's own reason) travel with the error.
        self.assertIn("error.status=response.status;error.reply=await response.json().catch(()=>null);throw error;", function_source("api"))

    def test_the_moment_chip_names_follow_the_language(self):
        self.assertIn("data-moment-label=\"${esc(moment[1])}\"", function_source("momentChip"))
        self.assertIn("$$('[data-moment-label]').forEach(el=>el.setAttribute('aria-label',text('Remove the filter {name}',{name:text(el.dataset.momentLabel)})));", APP_JS)

    def test_a_browser_that_keeps_nothing_says_so_once(self):
        self.assertIn("catch { if (!unkept) { unkept = true; toast('This browser is not keeping your bag. Play the playlist before you leave this page.'); } }", LESSONS_JS)

    def test_server_drawn_pages_show_the_bag_like_the_main_pages(self):
        header = (PORTAL / "app/templates/revival/_native_header.html").read_text(encoding="utf-8")
        self.assertIn("data-count-labels=\"{{ rt_forms('Your bag · {count} games') }}\"", header)
        self.assertNotIn("|tojson", header, "templates never use |tojson")
        native = (REVIVAL / "native.js").read_text(encoding="utf-8")
        self.assertIn("window.addEventListener('storage', event => { if (event.key === 'cbg-lesson-bag') showBag(); });", native)
        self.assertIn("new Intl.PluralRules(link.dataset.lang || 'en').select(count)", native)
        css = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".native-bag{position:relative;flex:none;display:grid;place-items:center;width:44px;height:44px;", css)
        self.assertIn("@media(max-width:460px){", css, "the compact top bar starts at 460 px, so 431-444 px phones fit too")

    def test_phone_and_contrast_fixes(self):
        css = (REVIVAL / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".ready-thumb>.reel-blank{display:grid;place-content:center;justify-items:center;height:auto;min-height:100%;", css,
                      "a tile without a picture grows to fit its name")
        self.assertIn(" .today-board.show-ready .ready-view{position:relative;inset:auto;container-type:inline-size;padding-top:92px}", css)
        self.assertIn(" .board-screen>.board-buttons,.ready-view>.board-buttons{top:40px}", css)
        self.assertIn("@media(forced-colors:active){.moment-choice input:checked+span{border:3px solid Highlight}}", css)
        self.assertIn(".gcard.compact .thumb-wrap>.card-free{left:7px;top:7px;padding:3px 7px;font-size:10px;max-width:calc(100% - 52px)}", css)


class BagAndReadyPhraseTests(unittest.TestCase):
    PHRASES = ["Your bag", "Your bag · {count} games", "Empty for now: press ＋ on any game.", "Add to playlist",
               "In your playlist", "Add {title} to your playlist", "Remove {title} from your playlist", "Remove {title}",
               "Play the playlist", "Edit in the playlist builder", "Build a playlist", "Removed “{title}”.",
               "Added “{title}”. {count} games in your playlist.", "A playlist holds up to 20 games.",
               "Ready for class", "Your playlist · {count} games", "Play in order", "Played on this board",
               "Today’s game", "Play {title}", "{count} more games",
               "This browser is not keeping your bag. Play the playlist before you leave this page."]
    PLURAL = ["Your bag · {count} games", "Your playlist · {count} games", "Added “{title}”. {count} games in your playlist.",
              "{count} more games"]

    def test_every_phrase_exists_in_all_ten_languages(self):
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            self.assertEqual([key for key in self.PHRASES if not catalog.get(key)], [], locale)
            if locale in ("ru", "es"):
                for key in self.PLURAL:
                    self.assertIsInstance(catalog[key], dict, f"{locale}: {key} counts with plural forms")


if __name__ == "__main__":
    unittest.main()
