"""Board codes (the owner's proposal, 7 Nov 2026): pick a game on your phone, then type its four characters into
the board's search. No signing in on the shared computer.

A game's board code is its existing short-link code (base 31 without 0, 1, i, l and o, plus a check letter), in
capitals. The top-bar search shows the coded game first, as its own suggestion; it never jumps on its own.
Synthetic games and accounts only. The browser gate checks the real search (board_codes_in_the_search).
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures
from test_home_page import function_source

PORTAL = Path(__file__).resolve().parents[1]
REVIVAL = PORTAL / "app/static/revival"
APP_JS = (REVIVAL / "app.js").read_text(encoding="utf-8")
LOCALES = ("en", "zh-TW", "es", "ru", "vi", "th", "ms-MY", "ko", "ja", "zh-Hans")


class BoardCodeTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def suggest(self, query, prefix="/api/library/"):
        client = self.fx.anon if "library" in prefix else self.fx.owner
        with client.get(prefix + "suggest", query_string={"q": query}) as response:
            self.assertEqual(response.status_code, 200)
            return response.get_json()

    def code_of(self, game):
        from app.services.game_activity import short_code
        return short_code(game["id"])

    def test_published_games_carry_their_board_code(self):
        game = self.fx.create_game(title="Code Moon Phonics")
        draft = self.fx.create_game(title="Code Draft Game", action="draft")
        with self.fx.anon.get(f"/api/library/game/{game['slug']}") as response:
            data = response.get_json()
        self.assertEqual(data["board_code"], self.code_of(game).upper())
        self.assertTrue(data["short_url"].endswith("/g/" + self.code_of(game)), "the same four characters as the short link")
        with self.fx.owner.get(f"/api/studio/game/{draft['slug']}") as response:
            self.assertNotIn("board_code", response.get_json(), "a draft has no code to share")

    def test_typing_the_code_suggests_the_game_first_in_any_case(self):
        game = self.fx.create_game(title="Code Space Spelling")
        self.fx.create_game(title="Code Other Game")
        code = self.code_of(game)
        for typed in (code, code.upper(), " " + code[:2] + " " + code[2:] + " ", code[:2] + "-" + code[2:]):
            for prefix in ("/api/library/", "/api/studio/"):
                data = self.suggest(typed, prefix)
                self.assertEqual((data["code"]["slug"], data["code"]["title"], data["code"]["board_code"]),
                                 (game["slug"], "Code Space Spelling", code.upper()), (typed, prefix))
                self.assertNotIn(game["slug"], [item["slug"] for item in data["games"]], "listed once, as the code's row")
        self.assertEqual(set(data["code"]) - {"board_code"}, set(data["code"]) & {"slug", "title", "username", "display_name",
                         "language_focus", "thumbnail", "stars", "external", "members_only"}, "only card fields")

    def test_full_width_characters_from_an_input_method_count(self):
        game = self.fx.create_game(title="Code Full Width")
        code = self.code_of(game)
        wide = "".join(chr(ord(ch) + 0xFEE0) for ch in code.upper())
        for typed in (wide, wide.lower(), code[:2] + "\u3000" + code[2:], code[:2] + "\u2014" + code[2:], code[:2] + "\u2212" + code[2:]):
            self.assertEqual((self.suggest(typed)["code"] or {}).get("slug"), game["slug"], repr(typed))

    def test_enter_on_the_games_page_names_the_coded_game(self):
        game = self.fx.create_game(title="Code Enter Game")
        code = self.code_of(game)
        with self.fx.anon.get("/api/library/catalogue", query_string={"q": code.upper()}) as response:
            data = response.get_json()
        self.assertEqual((data["code"]["slug"], data["code"]["board_code"]), (game["slug"], code.upper()),
                         "Enter (or Find games) on a code is never 'No games found'")
        with self.fx.anon.get("/api/library/catalogue", query_string={"q": "moon"}) as response:
            self.assertIsNone(response.get_json()["code"])
        with self.fx.anon.get("/api/library/catalogue", query_string={"sort": "newest"}) as response:
            self.assertIsNone(response.get_json()["code"], "no search, no code")

    def test_drafts_hidden_games_and_near_misses_never_match(self):
        draft = self.fx.create_game(title="Code Hidden Draft", action="draft")
        hidden = self.fx.create_game(title="Code Taken Down")
        self.fx.moderate(hidden, "unpublished")
        for game in (draft, hidden):
            self.assertIsNone(self.suggest(self.code_of(game))["code"], game["title"])
        live = self.fx.create_game(title="Code Live Game")
        code = self.code_of(live)
        from app.services.game_activity import ALPHABET
        wrong = code[:-1] + next(letter for letter in ALPHABET if letter != code[-1])
        self.assertIsNone(self.suggest(wrong)["code"], "a wrong check letter matches nothing")
        for typed in ("moon", "a", "zzzzzzzz", "k7m3k7m3", "<b>", ""):
            data = self.suggest(typed)
            self.assertIsNone(data.get("code"), typed)

    def test_a_carousel_game_is_found_and_keeps_its_sign_in_card(self):
        game = self.fx.create_game(title="Code Cup Game")
        admin = self.fx.login("operator")
        with self.fx.post(admin, f"/admin/games/{game['id']}/status", {"carousel": "1"}) as response:
            self.assertEqual(response.status_code, 302)
        data = self.suggest(self.code_of(game))
        self.assertEqual(data["code"]["slug"], game["slug"])
        self.assertTrue(data["code"]["members_only"], "▶ shows a visitor the sign-in card, as everywhere else")


class BoardCodePageTests(unittest.TestCase):
    def test_the_game_page_and_the_share_dialog_show_the_code(self):
        page = function_source("gamePage")
        self.assertIn("${g.board_code?`<div class=\"board-code\"><span>${T('Board code')}</span><b>${esc(g.board_code)}</b>"
                      "<button type=\"button\" class=\"btn btn-ghost btn-small\" data-action=\"copy-board-code\" data-code=\"${esc(g.board_code)}\" "
                      "${A('Copy board code')}>${icon('copy')}</button></div>`:''}", page)
        self.assertIn("<p class=\"share-board-code\">${T('Board code')} <b>${esc(g.board_code)}</b></p>", function_source("showShare"))
        self.assertIn("case 'copy-board-code':await copyValue(target.dataset.code||'');break;", APP_JS)

    def test_the_search_shows_the_coded_game_first_and_never_jumps(self):
        suggest = function_source("renderSuggest")
        self.assertIn("const coded=data.code?`<li class=\"sg-code\"><a data-nav href=\"${esc(url('game',{id:data.code.slug}))}\">"
                      "<span class=\"sg-code-chip\">${esc(data.code.board_code)}</span>", suggest)
        self.assertIn("${playButton(data.code,'sg-play')}</li>`:'';", suggest)
        self.assertIn("<ul class=\"sg-results\">${coded}${data.games.map(", suggest)
        self.assertNotIn("location.assign", suggest, "a code is only ever a suggestion")
        page = function_source("cataloguePage")
        self.assertIn("const coded=data.code?`<div class=\"catalogue-code\"><a data-nav href=\"${esc(url('game',{id:data.code.slug}))}\">", page)
        self.assertIn("</form>${coded}<div class=\"results-line\">", page, "named above the results")
        self.assertIn("${data.games.length?data.games.map(card).join(''):data.code?'':`<div class=\"empty\">", page,
                      "never 'No games found' under a code's game")
        self.assertNotIn("location.assign", page)

    def test_the_phrases_exist_in_all_ten_languages(self):
        for locale in LOCALES:
            catalog = json.loads((REVIVAL / "locales" / f"{locale}.json").read_text(encoding="utf-8"))
            for key in ("Board code", "Copy board code"):
                self.assertTrue(catalog.get(key), f"{locale}: {key}")
                if locale != "en":
                    self.assertNotEqual(catalog[key], key, f"{locale}: {key}")


if __name__ == "__main__":
    unittest.main()
