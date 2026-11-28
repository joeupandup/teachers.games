"""Global game search and the three Teachers.games menus."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")
MENUS = ("Games", "Create Games", "Full curricula")
NEW_KEYS = (*MENUS, "Browse by picture", "Browse by age", "Post your game", "Build a Playlist",
            "Played on this board", "Recent searches", "See all games for “{query}”",
            "Find a game about…", "Find a full curriculum", "Build your own lesson", "Participating schools")
GAMES_MENU = ("Browse by picture", "Browse by subject", "Browse by age", "Popular now", "Build a Playlist")
CLASSBOARD_BUTTON = ('<details class="door door-classboard"><summary><img src="/static/img/brand-icon-clean-64.png" '
                     'width="28" height="28" alt=""><span>ClassBoard Games</span></summary>')
ROW_FIELDS = {"slug", "title", "username", "display_name", "language_focus", "thumbnail", "stars", "external", "members_only"}


class TopBarSuggestionTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def suggest(self, query, client=None, prefix="/api/library"):
        response = (client or self.fx.anon).get(prefix + "/suggest", query_string={"q": query})
        self.assertEqual(response.status_code, 200, response.data[:200])
        return response.get_json()

    def test_an_empty_box_searches_nothing(self):
        self.fx.create_game(title="Comet Count")
        for query in ("", "   ", "\t"):
            with self.subTest(query=query):
                self.assertEqual(self.suggest(query), {"games": [], "total": 0})

    def test_published_matches_only_five_small_rows_for_visitors_and_owners(self):
        for number in range(7):
            self.fx.create_game(title=f"Comet Count {number}")
        self.fx.create_game(title="Comet Count private", action="draft")
        self.fx.create_game(title="Ocean Opposites")
        for prefix, client in (("/api/library", None), ("/api/studio", self.fx.owner)):
            with self.subTest(prefix=prefix):
                data = self.suggest("comet", client, prefix)
                self.assertEqual(data["total"], 7)
                self.assertEqual(len(data["games"]), 5)
                for game in data["games"]:
                    self.assertLessEqual(set(game), ROW_FIELDS)
                    self.assertRegex(game["title"], r"^Comet Count \d$")
                    self.assertEqual(game.get("stars", {"count": 0})["count"], 0)

    def test_best_match_comes_first_and_long_text_is_cut_not_refused(self):
        self.fx.create_game(title="Planet Word Hunt")
        self.fx.create_game(title="Word Volcano")
        data = self.suggest("planet word")
        self.assertEqual(data["games"][0]["title"], "Planet Word Hunt")
        self.assertEqual(self.suggest("planet " + "x" * 500)["games"], [])


class TopBarMarkupTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def header(self, client, path="/settings/security"):
        with client.get(path) as response:
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
        return html.split('<header class="site-header" id="header">')[1].split("</header>")[0]

    def test_server_drawn_bar_signed_in(self):
        header = self.header(self.fx.owner)
        self.assertIn('<nav class="top-doors"', header)
        self.assertEqual(header.split('<nav class="top-doors"')[1].split("</nav>")[0].count('<details class="door'), 3)
        self.assertIn('action="/games"', header)
        # Signed in, the round button is the teacher's own picture with a green tick (owner, 22 Nov 2026).
        account = header.split('<details class="account-menu is-signed-in">')[1].split(CLASSBOARD_BUTTON)[0]
        self.assertRegex(account, r'^<summary aria-label="Account"><img class="avatar" [^>]+>'
                                  r'<i class="account-tick" aria-hidden="true"></i></summary>')
        self.assertIn("@creator", account)
        self.assertIn('href="/settings/security"', account)
        self.assertRegex(account, r'<form class="header-menu-signout" action="/logout" method="post">'
                                  r'<input type="hidden" name="csrf_token" value="[^"]+">')
        self.assertIn('role="radiogroup"', account)
        self.assertEqual(account.count("data-native-theme="), 3)
        self.assertNotIn("header-signout", header.replace("header-menu-signout", ""))

    def test_primary_menus_match_on_desktop_and_phone(self):
        # Owner, 22 Nov 2026: the site's name is written once, in the logo. The games menu rolls down from the
        # arrow beside the logo (no words there; readers hear "Games"), then Create Games, then Full Curricula
        # with "Build your own lesson" under it. The phone's menu names all three.
        for client, signed_in in ((self.fx.anon, False), (self.fx.owner, True)):
            with self.subTest(signed_in=signed_in):
                header = self.header(client, "/settings/security" if signed_in else "/login")
                desktop = header.split('<nav class="top-doors"')[1].split("</nav>")[0]
                phone = header.split('<details class="mobile-menu">')[1].split("</nav>")[0]
                self.assertIn('<details class="door door-browse"><summary aria-label="Games"><svg class="ico"', desktop)
                self.assertEqual(re.findall(r"<summary>([^<]+)", desktop), ["Create Games", "Full Curricula"])
                self.assertEqual(re.findall(r"<summary>([^<]+)", phone),
                                 ["Games", "Create Games", "Full Curricula", "ClassBoard Games", "Participating schools"])
                for markup in (desktop, phone):
                    self.assertNotIn("Teachers Games", markup)
                    games, rest = markup.split("Create Games")
                    # This fixture is the old portal, where the Game Party is open; Teachers.games closes it
                    # (D87, tests/test_clean_install.py) and the menu ends at "Build a Playlist".
                    self.assertEqual(re.findall(r">([^<>]+)</a>", games), [*GAMES_MENU, "Game Party"])
                    create, curricula = rest.split("Full Curricula")
                    self.assertEqual(re.findall(r">([^<>]+)</a>", create),
                                     ["Make a game", "Post your game", "Game recipes", "For creators"])
                    curricula = curricula.split("ClassBoard Games")[0]
                    self.assertEqual(re.findall(r">([^<>]+)</a>", curricula),
                                     ["Find a full curriculum", "Lesson library", "Build your own lesson"])
                    self.assertNotIn(">My lessons<", markup, "a teacher's own lessons are in the account menu")
                account = header.split('<details class="account-menu')[1].split(CLASSBOARD_BUTTON)[0]
                self.assertEqual(">My lessons<" in account, signed_in)

    def test_the_logo_names_the_site_once_and_classboard_games_is_on_the_very_right(self):
        # Owner, 22 Nov 2026 (decision D90): his final logo on the left, and the name written nowhere else in the
        # bar; no post button (Post your game is in Create Games); then, after the account, a ClassBoard Games
        # button on the very right. It opens that site and the schools that take part, Wellesley Portal first:
        # the one school he named, in the one place he named.
        site = 'href="https://classboardgames.com/" target="_blank" rel="noopener noreferrer">ClassBoardGames.com<'
        school = '<a href="https://wellesley.classboardgames.com/" target="_blank" rel="noopener noreferrer">Wellesley Portal<'
        for client, path in ((self.fx.anon, "/login"), (self.fx.owner, "/settings/security")):
            with self.subTest(path=path):
                header = self.header(client, path)
                self.assertLess(header.index('class="brand teachers-brand"'), header.index('<nav class="top-doors"'))
                self.assertEqual(header.count("teachers-games-logo-side.svg"), 1)
                # On the dark theme the same logo with light lettering stands in its place (owner, 23 Nov 2026).
                brand = header.split('class="brand teachers-brand"')[1].split("</a>")[0]
                self.assertRegex(brand, r'(?s)<img class="teachers-logo" src="/static/revival/assets/teachers-games-logo-side\.svg"'
                                        r'[^>]*>\s*<img class="teachers-logo teachers-logo-dark" '
                                        r'src="/static/revival/assets/teachers-games-logo-side-dark\.svg" width="140" height="46" alt="">')
                for gone in ("Teachers Games", "header-publish", "sister-site", "teachers-games-mark.svg",
                             "teachers-games-wordmark.svg"):
                    self.assertNotIn(gone, header)
                utilities = header.split('<div class="utilities">')[1]
                self.assertEqual(utilities.count(CLASSBOARD_BUTTON), 1)
                self.assertLess(utilities.index('<details class="account-menu'), utilities.index(CLASSBOARD_BUTTON))
                self.assertLess(utilities.index(CLASSBOARD_BUTTON), utilities.index('<details class="mobile-menu">'))
                desk, phone = utilities.split(CLASSBOARD_BUTTON)[1].split('<details class="mobile-menu">')
                for menu in (desk, phone.split('<div class="mm-group mm-classboard">')[1]):
                    self.assertEqual(menu.count(site), 1)
                    self.assertEqual(menu.count(school), 1)
                    self.assertLess(menu.index(site), menu.index("<summary>Participating schools<"))
                    self.assertLess(menu.index("<summary>Participating schools<"), menu.index(school))
                self.assertEqual(header.lower().count("wellesley"), 4, "the school is named in this menu and nowhere else")
        shell = APP_JS[APP_JS.index("function shell(){"):APP_JS.index("// Board view (the owner's proposal")]
        self.assertIn("${languageMenu()}${accountMenu}${classboardMenu()}${mobileMenu}</div></div>", shell)
        self.assertIn("<div class=\"mm-group mm-classboard\"><details><summary>ClassBoard Games${icon('chevron')}</summary>"
                      "<div>${classboardLinks()}</div></details></div>", shell)
        for gone in ("header-publish", "sisterSite", "sister-site", "teachers-games-mark.svg", "teachers-games-wordmark.svg"):
            self.assertNotIn(gone, APP_JS)
        menu = APP_JS[APP_JS.index("const SCHOOLS="):APP_JS.index("function shell(){")]
        self.assertIn("const SCHOOLS=[['Wellesley Portal','https://wellesley.classboardgames.com/']];", menu)
        self.assertIn("out('ClassBoardGames.com','https://classboardgames.com/?lang='+language)", menu)
        self.assertIn('target="_blank" rel="noopener noreferrer">', menu)
        self.assertIn("${T('Participating schools')}", menu)
        self.assertEqual(APP_JS.lower().count("wellesley"), 2)
        self.assertEqual(APP_JS.count("teachers-games-logo-side.svg"), 1)
        self.assertEqual(APP_JS.count('<img class="teachers-logo teachers-logo-dark" src="${base}/static/revival/assets/'
                                      'teachers-games-logo-side-dark.svg" width="140" height="46" alt="">'), 1)
        # The artwork is the owner's own file, byte for byte.
        import hashlib
        for name, digest in (("teachers-games-logo-side.svg", "ed627e88e5b6c8757f83cf32bd55532c3bd183a149c2a964b5b83df30d04d708"),
                             ("teachers-games-logo-below.svg", "0a606ed02c023b8145c37855f7659f632aa5f830c28a7c044ea88d22a324cecc")):
            self.assertEqual(hashlib.sha256((REVIVAL / "assets" / name).read_bytes()).hexdigest(), digest, name)
        for old in ("teachers-games-icon.svg", "teachers-games-icon-32.png", "teachers-games-logo.svg",
                    "teachers-games-mark.svg", "teachers-games-wordmark.svg"):
            self.assertFalse((REVIVAL / "assets" / old).exists(), f"{old}: the earlier logo is not served")

    def test_on_the_dark_theme_the_logo_has_light_lettering_and_no_plate(self):
        # Owner, 23 Nov 2026, on the white box that stood behind the logo in dark mode: "doesn't it look ... weird
        # ... Can we maybe invert the color". The dark files are his artwork with three colour changes and nothing
        # else: the two lettering shapes and the ring of the dot take the book's own white. The book is untouched.
        shapes = lambda text: re.findall(r"<[^>]+>", text)
        for kind in ("side", "below"):
            with self.subTest(kind=kind):
                light = (REVIVAL / "assets" / f"teachers-games-logo-{kind}.svg").read_text(encoding="utf-8")
                dark = (REVIVAL / "assets" / f"teachers-games-logo-{kind}-dark.svg").read_text(encoding="utf-8")
                note = dark[dark.index("<desc>"):dark.index("</desc>\n") + len("</desc>\n")]
                self.assertIn("three colour changes and nothing else", note)
                rest = dark.replace(note, "")
                self.assertEqual(len(rest), len(light))
                before, after = shapes(light), shapes(rest)
                changed = [index for index, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
                self.assertEqual(changed, [len(before) - 4, len(before) - 3, len(before) - 2], "the last three shapes")
                self.assertEqual([before[index].split(" ", 1)[0] for index in changed], ["<path", "<circle", "<path"])
                for index in changed:
                    self.assertEqual(before[index].count("#022126"), 1)
                    self.assertEqual(before[index].replace("#022126", "#FDFDFD"), after[index])
        look = (REVIVAL / "teachers-look.css").read_text(encoding="utf-8")
        self.assertIn("""img.teachers-logo.teachers-logo-dark, img.hero-logo.hero-logo-dark,
:root[data-theme=dark] img.teachers-logo:not(.teachers-logo-dark),
:root[data-theme=dark] img.hero-logo:not(.hero-logo-dark) { display: none; }
:root[data-theme=dark] img.teachers-logo.teachers-logo-dark,
:root[data-theme=dark] img.hero-logo.hero-logo-dark { display: block; }""", look)
        self.assertNotIn(":root[data-theme=dark] .brand.teachers-brand {", look, "no plate behind the logo")
        for page in ("about.html", "home.html"):
            template = (PORTAL / "app/templates/public" / page).read_text(encoding="utf-8")
            self.assertEqual(template.count("teachers-games-logo-below.svg"), 1, page)
            self.assertEqual(template.count('<img class="hero-logo hero-logo-dark" src="{{ url_for(\'static\', '
                                            'filename=\'revival/assets/teachers-games-logo-below-dark.svg\') }}" alt="">'), 1, page)

    def test_the_desk_spacing_of_the_bar_stays_off_phones(self):
        # 23 Nov 2026: at 345 px the menu button was pushed off the screen, because the desk steps' spacing applied
        # on phones too. They stop at 1,024 px; under 375 px the logo and the controls give up a few pixels each.
        look = (REVIVAL / "teachers-look.css").read_text(encoding="utf-8")
        for rule in ("#header .header-inner { gap: 10px; }", "#header .utilities { gap: 7px; }",
                     "#header .header-inner { gap: 7px; }", "#header .utilities { gap: 5px; }"):
            block = look[:look.index(rule)].rsplit("@media", 1)[1]
            self.assertTrue(block.lstrip().startswith("(min-width: 1024px) and (max-width: 1"), rule)
        phones = look[look.index("/* Phones. The logo is wider than the square mark"):look.index("/* The home page: the door to full curricula")]
        self.assertIn("@media (max-width: 460px) {\n  #header, #header.is-scrolled { --header-brand-icon-size: 32px; }", phones)
        self.assertIn("@media (max-width: 374px) {\n  #header, #header.is-scrolled { --header-brand-icon-size: 30px; }", phones)
        self.assertIn("@media (max-width: 340px) {\n  #header, #header.is-scrolled { --header-brand-icon-size: 26px; }", phones)

    def test_library_release_flag_applies_to_both_navigation_surfaces(self):
        with self.fx.app.test_client() as client:
            original = self.fx.app.config["LESSONS_ENABLED"]
            self.addCleanup(self.fx.app.config.__setitem__, "LESSONS_ENABLED", original)
            self.assertEqual(self.header(client, "/login").count(">Lesson library<"), 2 if original else 0)
            self.fx.app.config["LESSONS_ENABLED"] = False
            self.assertNotIn(">Lesson library<", self.header(client, "/login"))

    def test_account_email_uses_portal_brand_in_english_and_mandarin(self):
        from app.services import mailer
        with patch.object(mailer, "send_mail") as mail:
            for locale in ("en", "zh-TW"):
                for send in (mailer.verification_email, mailer.reset_email):
                    with self.subTest(locale=locale, action=send.__name__):
                        send("teacher@example.invalid", "teacher", "https://example.invalid/fixture", locale=locale)
                        _, subject, body = mail.call_args.args
                        self.assertIn("Teachers.games", subject)
                        self.assertIn("Teachers.games", body)
                        self.assertIn("https://example.invalid/fixture", body)

    def test_server_drawn_bar_signed_out(self):
        header = self.header(self.fx.anon, "/login")
        account = header.split('<details class="account-menu">')[1].split(CLASSBOARD_BUTTON)[0]
        # Signed out, the button says so in words (owner, 22 Nov 2026).
        self.assertRegex(account, r'(?s)^<summary aria-label="Sign in"><svg class="ico"[^>]*>.*?</svg>'
                                  r'<span class="account-word">Sign in</span></summary>')
        self.assertIn('class="btn btn-blue header-menu-signin" href="/login"', account)
        self.assertIn('href="/register"', account)
        self.assertNotIn("csrf_token", account)
        self.assertNotIn("@", account)


NODE = shutil.which("node") or "/usr/local/bin/node"


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class SuggestionRaceTests(unittest.TestCase):
    """renderSuggest and closeSuggest from the real app.js, run in Node with a stand-in page."""

    def run_page(self, body):
        from test_home_page import function_source
        script = r"""
const RECENT_KEY='r',PLAYED_KEY='p',TOP_SUBJECTS=[],onMain=false,base='',portal='';
let composing=false,suggestTimer=0,suggestAbort=null,popularPromise=null,suggestRun=0;const suggestCache=new Map();
const backendUrl=u=>u,esc=v=>String(v??''),T=k=>k,text=k=>k,icon=()=>'',url=()=>'/g',starCap=()=>'',agentSearchSoon=()=>'',playButton=()=>'';
const localStorage={getItem:()=>null,setItem(){}};const document={activeElement:null};
const input={value:'',setAttribute(k,v){this[k]=v;}},panel={hidden:true,innerHTML:'',contains:()=>false},header={classList:{remove(){},contains:()=>false}};
const $=sel=>({'.top-search input':input,'#top-suggest':panel,'#header':header})[sel]||null;
const api=()=>Promise.resolve({games:[]});
const answers=[];globalThis.fetch=(address)=>new Promise(resolve=>answers.push({address,send:titles=>resolve({ok:true,json:async()=>({games:titles.map(t=>({slug:t,title:t})),total:titles.length})})}));
""" + "".join(function_source(name) for name in ("storedList", "tooShort", "gameCover", "suggestThumb", "chartRows", "closeSuggest", "renderSuggest")) + body
        completed = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_an_answer_after_escape_does_not_reopen_the_list(self):
        out = self.run_page("""(async()=>{input.value='spel';const pending=renderSuggest();await null;closeSuggest();
            answers[0].send(['Spelling Bee Relay']);await pending;console.log(JSON.stringify({hidden:panel.hidden,html:panel.innerHTML}));})();""")
        self.assertEqual(out, {"hidden": True, "html": ""})

    def test_an_older_answer_never_replaces_a_newer_one(self):
        out = self.run_page("""(async()=>{input.value='spe';const first=renderSuggest();await null;input.value='spel';const second=renderSuggest();await null;
            answers[1].send(['Newer']);await second;answers[0].send(['Older']);await first;
            console.log(JSON.stringify({hidden:panel.hidden,newer:panel.innerHTML.includes('Newer'),older:panel.innerHTML.includes('Older')}));})();""")
        self.assertEqual(out, {"hidden": False, "newer": True, "older": False})


class TopBarScriptTests(unittest.TestCase):
    """Rules the page script must keep; the browser gate checks the behaviour itself."""

    def setUp(self):
        self.script = (REVIVAL / "app.js").read_text(encoding="utf-8")

    def function(self, name):
        start = self.script.index(f"function {name}(")
        return self.script[start:self.script.index("\n", start)]

    def test_search_box_is_a_labelled_combobox_tied_to_its_list(self):
        shell = self.script[self.script.index("function shell(){"):self.script.index("const RECENT_KEY")]
        self.assertIn('role="combobox"', shell)
        self.assertIn('aria-controls="top-suggest"', shell)
        self.assertIn('aria-expanded="false"', shell)
        self.assertIn('aria-haspopup="dialog"', shell)
        self.assertRegex(shell, r'<div class="top-suggest" id="top-suggest" role="dialog" [^>]*aria-label="[^"]+" hidden></div>')

    def test_the_search_asks_what_the_game_is_about(self):
        # Owner, 22 Nov 2026: "It has to be something better than what are you teaching."
        native = (PORTAL / "app/templates/revival/_native_header.html").read_text(encoding="utf-8")
        for source in (self.script, native, (REVIVAL / "lessons.js").read_text(encoding="utf-8")):
            self.assertNotIn("What are you teaching?", source)
        self.assertIn('data-p="Find a game about…" placeholder="${esc(text(\'Find a game about…\'))}"', self.script)
        self.assertIn("""aria-label="{{ rt('Find a game about…') }}" placeholder="{{ rt('Find a game about…') }}">""", native)

    def test_light_is_the_look_unless_a_teacher_chooses_otherwise(self):
        # Owner, 22 Nov 2026: he saw the dark theme (his computer is set to dark) and asked for the light one
        # back. Dark and System stay one tap away in the account menu and the footer.
        self.assertIn("readPref('theme','light')", self.script)
        boot = (REVIVAL / "boot.js").read_text(encoding="utf-8")
        self.assertIn("let theme = 'light';", boot)
        self.assertIn("if (!['light','dark','system'].includes(theme)) theme = 'light';", boot)
        self.assertIn("let theme='light';try{theme=localStorage.getItem('cbg-theme')||theme;}catch{}",
                      (REVIVAL / "native.js").read_text(encoding="utf-8"))
        for source in (self.script, boot):
            self.assertNotIn("'theme','system'", source)
            self.assertNotIn("theme = 'system'", source)

    def test_only_published_slugs_are_remembered(self):
        from test_home_page import function_source

        remember = function_source("rememberPlayed")
        self.assertIn("game.status!=='published'", remember)
        self.assertIn("storeList(PLAYED_KEY,[game.slug,...playedSlugs()", remember)
        self.assertNotIn("thumbnail", remember)
        self.assertIn(".slice(0,6)", remember)
        self.assertIn(".slice(0,5)", self.function("rememberSearch"))
        # Storage can be missing or blocked (private windows, school policies): never let it break the page.
        for name in ("storedList", "storeList"):
            self.assertRegex(self.function(name), r"try\{.*\}catch\{")

    def test_no_search_while_a_chinese_or_japanese_word_is_being_composed(self):
        self.assertIn("input.addEventListener('compositionstart',()=>{composing=true;});", self.script)
        self.assertIn("input.addEventListener('input',()=>{if(!composing)showSuggest();});", self.script)
        self.assertIn("[\\u3040-\\u30ff\\u3400-\\u9fff\\uac00-\\ud7af]", self.function("tooShort"))

    def test_new_phrases_exist_in_all_ten_languages(self):
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in NEW_KEYS:
                with self.subTest(locale=locale, key=key):
                    self.assertIn(key, catalog)
                    self.assertTrue(catalog[key].strip())
                    if locale != "en":
                        self.assertNotEqual(catalog[key], key)
                    self.assertEqual(set(re.findall(r"\{(\w+)\}", catalog[key])), set(re.findall(r"\{(\w+)\}", key)))


if __name__ == "__main__":
    unittest.main()
