"""The owner's Choice A (28 Nov 2026), in the page script.

While Teachers.games' sign-up is closed, a visitor is not asked to publish, share a prompt or make an account: each of
those leads to a closed door. A signed-in teacher keeps every way in, and once sign-up opens the pages look as they
did before. The home page says once, beside its heading, that the games are free. The server's own pages follow the
same rule (test_clean_install).
"""
import json
from pathlib import Path
import re
import unittest

from tests.test_home_page import NODE, run_node

APP_JS = (Path(__file__).resolve().parents[1] / "app" / "static" / "revival" / "app.js").read_text(encoding="utf-8")
# The doors that are shut to a visitor while sign-up is closed: sign-up itself, and posting a game or a prompt.
DOORS = re.compile(r'href="[^"]*/(?:register|publish|share-recipe)[/?"]')
TEACHER = {"username": "creator", "display_name": "Creator", "role": "teacher"}


def draw(closed, user, clean=True):
    """The parts the page script draws for everyone, run in Node with the page's own functions."""
    return run_node(["visitorShut", "footerGroup", "lessonLibraryLink", "footerMarkup", "crumb", "pageTop", "loginPanel",
                     "recipeCards", "portfolioIntro", "signInHref", "playGate", "homeBand", "howPage"], f"""
        const signupClosed = {json.dumps(closed)}, cleanInstance = {json.dumps(clean)};
        let state = {{user: {json.dumps(user)}}};
        const cfg = {{lessonLibrary: '0'}}, portal = 'https://teachersgames.org', language = 'en';
        const location = {{pathname: '/games/fruit-count', search: ''}};
        const link = (view, label, cls = '', args = {{}}) => `<a data-nav class="${{cls}}" href="/${{view}}/">${{T(label)}}</a>`;
        const A = key => `aria-label="${{esc(key)}}"`;
        const brand = () => '', footerThemeButtons = () => '', gap = () => ' ', glyph = () => '';
        const TOP_SUBJECTS = ['Mathematics'], CBGLocales = [['en', 'English', 'en']];
        let gateCount = 0;
        console.log(JSON.stringify({{footer: footerMarkup(), login: loginPanel(), recipes: recipeCards([]),
            filtered: recipeCards([], true), portfolio: portfolioIntro(), gate: playGate({{slug: 'fruit-count', members_only: true}}),
            band: homeBand(), how: howPage()}}));""")


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class PageScriptTests(unittest.TestCase):
    def test_a_visitor_meets_no_shut_door_while_sign_up_is_closed(self):
        parts = draw(True, None)
        for name, html in parts.items():
            with self.subTest(part=name):
                self.assertEqual([], DOORS.findall(html))
        self.assertNotIn("Create account", parts["login"])
        self.assertIn("/login?next=%2Fgames%2Ffruit-count&amp;lang=en", parts["gate"], "the gate still offers Sign in")
        self.assertNotIn("New here?", parts["gate"])
        self.assertIn("Every great game starts with an idea.", parts["recipes"])
        self.assertNotIn("Share the prompt behind your game", parts["recipes"], "no request to share in the empty box")
        self.assertIn("View all recipes", parts["filtered"], "an empty search is unchanged")
        self.assertIn("Your teaching portfolio, wherever you teach.", parts["portfolio"])
        self.assertNotIn('class="row"></div>', parts["portfolio"], "no empty row of buttons")

    def test_a_signed_in_teacher_keeps_every_way_in_while_sign_up_is_closed(self):
        parts = draw(True, TEACHER)
        self.assertIn('href="/publish/">', parts["footer"])
        self.assertIn('href="/share-recipe/">', parts["footer"])
        self.assertIn('href="/share-recipe/">', parts["recipes"])
        self.assertIn('href="/publish/">', parts["recipes"])
        self.assertIn("Share the prompt behind your game", parts["recipes"])
        self.assertIn('href="/publish/">', parts["how"])
        self.assertIn("View my portfolio", parts["portfolio"])

    def test_an_open_sign_up_keeps_the_invitations(self):
        parts = draw(False, None)
        self.assertIn('href="/publish/">', parts["footer"])
        self.assertIn('href="/share-recipe/">', parts["footer"])
        self.assertIn("/register?lang=en", parts["login"])
        self.assertIn("Create account", parts["login"])
        self.assertIn("/register?lang=en", parts["portfolio"])
        self.assertIn("/register?lang=en", parts["gate"])
        self.assertIn("New here? Create a free account", parts["gate"])
        self.assertIn("Share the prompt behind your game", parts["recipes"])
        self.assertIn('href="/publish/">', parts["how"])

    def test_teachers_games_home_page_says_once_beside_its_heading_that_the_games_are_free(self):
        for closed, user in ((True, None), (True, TEACHER), (False, None)):
            with self.subTest(closed=closed, signed_in=bool(user)):
                band = draw(closed, user)["band"]
                self.assertEqual(1, band.count('data-t="Every game is free."'))
                self.assertIn('<div class="band-title"><h1 id="home-heading">', band)
                self.assertIn('</h1><p class="band-free"><span data-t="Every game is free.">', band)
        self.assertEqual(1, APP_JS.count("'Every game is free.'"), "said once on the whole site")
        # Only on Teachers.games: the old portal's profile of this code keeps its band as it was.
        band = draw(False, None, clean=False)["band"]
        self.assertNotIn("Every game is free.", band)
        self.assertNotIn("band-free", band)


class GuardedInvitationsTests(unittest.TestCase):
    """Parts drawn inside larger functions (the bar, the home page, the inner pages) are checked in the source."""

    def test_each_invitation_a_visitor_could_meet_is_guarded(self):
        for guarded in (
            "['Create Games',link('make-game','Make a game')+(visitorShut()?'':link('publish','Post your game'))+",
            """${T('Sign in')}</a>${signupClosed?'':`<a href="${esc(portal+'/register?lang='+language)}">${T('Create account')}</a>`}`;""",
            """ ${visitorShut()?'':`<section class="section"><div class="wrap"><div class="creator-band">""",
            "</span></p>${visitorShut()?'':link('share-recipe','Share a prompt','btn btn-primary')}</div>",
            "${visitorShut()?'':link('publish','Publish your game','btn btn-blue')}",
            "${visitorShut()?'':link('publish','Post your game','btn btn-outline')}</div>",
            "${link('recipes','Browse game recipes','btn btn-primary')}${visitorShut()?'':link('publish','Publish a game','btn btn-outline')}",
            "separately.\")}</p>${visitorShut()?'':link('publish','Publish a game','btn btn-primary')}</div>",
        ):
            with self.subTest(guarded=guarded[:60]):
                self.assertEqual(1, APP_JS.count(guarded))
        self.assertEqual("const signupClosed=cfg.signup==='closed';", re.search(r"const signupClosed=[^\n]*", APP_JS).group(0))
        self.assertIn("function visitorShut(){return signupClosed&&!state.user;}", APP_JS)

    def test_no_new_unguarded_invitation(self):
        """Every link to sign-up, posting a game or sharing a prompt is guarded, or is drawn only for a signed-in
        teacher. A new one that is neither fails here."""
        functions = [(m.start(), m.group(1)) for m in re.finditer(r"^(?:async )?function (\w+)\(", APP_JS, re.M)]
        signed_in_only = {"dashboardPage", "gamePromptFields", "profileStudioHeader", "copyrightNotice"}
        guards = ("visitorShut()?'':", "signupClosed?'':", "!cleanInstance||state.user?", "g.owned?", "r.owned?")
        # Whole guarded stretches: the home page's creator band, and the empty recipes box's request and buttons.
        regions = []
        for opening, closing in (("""${visitorShut()?'':`<section class="section"><div class="wrap"><div class="creator-band">""",
                                  "</section>`}"), ("${filtered||!visitorShut()?`", "</div>`:''}")):
            start = APP_JS.index(opening)
            regions.append((start, APP_JS.index(closing, start)))
        unguarded = []
        for match in re.finditer(r"link\('(?:publish|share-recipe)'|url\('(?:publish|share-recipe)'|'/register\?", APP_JS):
            owner = [name for start, name in functions if start < match.start()][-1]
            if owner in signed_in_only or any(start < match.start() < end for start, end in regions):
                continue
            if not any(guard in APP_JS[max(0, match.start() - 120):match.start()] for guard in guards):
                unguarded.append((owner, APP_JS[match.start():match.start() + 50]))
        self.assertEqual([], unguarded)


if __name__ == "__main__":
    unittest.main()
