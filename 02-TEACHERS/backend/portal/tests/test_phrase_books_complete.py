"""Every phrase the site writes out in its code exists in all ten phrase books (28 Nov 2026 review).

The page script (T('...'), text('...'), A('...')), the templates and the Python code (rt('...')) look a phrase up by
its English text; a phrase missing from a book shows in English on that language's pages, as "Published games will
appear here." did on the 國語 home page of an empty site. This reads every phrase written out in full in those calls
(the whole argument, or both arms of a `cond ? 'a' : 'b'`) and checks it against each book. It does not see a phrase
passed in through a variable or built at run time: those are covered where they are built (the two closed pages
below; the avatars, test_avatar_set), or not at all, so English can still slip in that way.

Two sentences side by side: Mandarin and Japanese put no space after their full stop (。), other languages do. The
page script's gap follows a language switch made without a reload; the server's templates use the page's language."""
import json
from pathlib import Path
import re
import sys
import unittest

from tests.test_home_page import NODE, run_node

APP = Path(__file__).resolve().parents[1] / "app"
BOOKS = APP / "static" / "revival" / "locales"
LANGUAGES = ("en", "es", "ja", "ko", "ms-MY", "ru", "th", "vi", "zh-Hans", "zh-TW")
_LOOKUPS = r"(?:T|rt|text|A)"
_LIT = r"""(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)")"""
_WHOLE = re.compile(r"(?<![\w.$])" + _LOOKUPS + r"\(\s*" + _LIT + r"\s*[,)]")
_EITHER = re.compile(r"(?<![\w.$])" + _LOOKUPS + r"\(\s*[\w.!]+\s*\?\s*" + _LIT + r"\s*:\s*" + _LIT + r"\s*\)")
# The closed sign-up and password-reset pages pass their words through rt() as variables (routes/auth.py,
# clean_instance.SIGNUP_CLOSED), so the scan cannot see them.
CLOSED_PAGES = ("Sign up", "Sign-up is closed for now.", "Password reset",
                "Password reset by e-mail is unavailable for now.")


def _text(groups):
    return [g.replace("\\'", "'").replace('\\"', '"') for g in groups if g is not None]


def literal_phrases():
    found = {}
    sources = [*sorted((APP / "static" / "revival").glob("*.js")), *sorted((APP / "templates").rglob("*.html")),
               *sorted(APP.rglob("*.py"))]
    for path in sources:
        source = path.read_text(encoding="utf-8")
        if path.suffix == ".py" and "rt(" not in source:
            continue
        for pattern in (_WHOLE, _EITHER):
            for match in pattern.finditer(source):
                for phrase in _text(match.groups()):
                    if re.search(r"[A-Za-z]", phrase):
                        found.setdefault(phrase, set()).add(str(path.relative_to(APP)))
    return found


def book(language):
    return json.loads((BOOKS / (language + ".json")).read_text(encoding="utf-8"))


class PhraseBooksCompleteTests(unittest.TestCase):
    def test_the_ten_books_exist(self):
        self.assertEqual(sorted(LANGUAGES), sorted(path.stem for path in BOOKS.glob("*.json")))

    def test_every_literal_phrase_is_in_every_book(self):
        phrases = literal_phrases()
        self.assertGreater(len(phrases), 1000, "the scan reads the page script, the templates and the code")
        for language in LANGUAGES:
            entries = book(language)
            missing = sorted(phrase for phrase in phrases if phrase not in entries)
            with self.subTest(language=language):
                self.assertEqual([], [f"{phrase!r} ({', '.join(sorted(phrases[phrase]))})" for phrase in missing])

    def test_the_closed_pages_words_are_in_every_book(self):
        for language in LANGUAGES:
            entries = book(language)
            for phrase in CLOSED_PAGES:
                with self.subTest(language=language, phrase=phrase):
                    self.assertTrue(phrase in entries, f"{phrase!r} is missing from the {language} book")
                    if language != "en":
                        self.assertNotEqual(phrase, entries[phrase], "translated, not copied")

    def test_the_new_phrases_keep_their_placeholders_and_names(self):
        english = book("en")
        for language in LANGUAGES:
            entries = book(language)
            for phrase, value in entries.items():
                if not isinstance(value, str) or phrase not in english:
                    continue
                with self.subTest(language=language, phrase=phrase[:60]):
                    self.assertEqual(sorted(re.findall(r"\{\w+\}", phrase)), sorted(re.findall(r"\{\w+\}", value)))
                    for name in ("Teachers.games", "ClassBoardGames.com"):
                        if name in phrase:
                            self.assertIn(name, value)


@unittest.skipUnless(Path(NODE).exists(), "Node is needed to run the page functions")
class SentenceGapTests(unittest.TestCase):
    def test_mandarin_and_japanese_put_no_space_after_their_full_stop(self):
        gaps = run_node(["sentenceGap", "gap"], """
            var language;
            const out = {};
            for (const code of ['en','es','ja','ko','ms-MY','ru','th','vi','zh-Hans','zh-TW']) { language = code; out[code] = [sentenceGap(), gap()]; }
            console.log(JSON.stringify(out));""")
        for code, (plain, marked) in gaps.items():
            with self.subTest(language=code):
                expected = "" if code in ("zh-TW", "zh-Hans", "ja") else " "
                self.assertEqual(expected, plain)
                self.assertEqual(f"<span data-gap>{expected}</span>", marked)

    def test_a_language_switch_without_a_reload_refreshes_the_gap(self):
        app = (APP / "static" / "revival" / "app.js").read_text(encoding="utf-8")
        start = app.index("function applyLanguage(){")
        body = app[start:app.index("\n}", start)]
        self.assertIn("('[data-gap]').forEach(el=>el.textContent=sentenceGap());", body)

    def test_each_pair_of_sentences_is_joined_by_the_gap(self):
        app = (APP / "static" / "revival" / "app.js").read_text(encoding="utf-8")
        self.assertIn("${T('Whole-class games for your board.')}${gap()}${T('Made by teachers.')}", app)
        self.assertIn("text('Whole-class games for your board.')+sentenceGap()+text('Made by teachers.')", app)
        self.assertIn("on a public site.')}${gap()}${T(cfg.holdFlagged==='1'?'We check every game.", app)
        self.assertIn("<strong>${T('Only post what is yours to share.')}</strong>${gap()}${body}${gap()}<a ", app)
        self.assertEqual([], re.findall(r"""[.!?]'\)\} \$\{T\(""", app), "no two sentences joined by a bare space")
        self.assertNotIn("</strong> ${", app)
        for template, pair in (("revival/_native_footer.html", "{{ rt('Whole-class games for your board.') }}{{ sentence_gap() }}{{ rt('Made by teachers.') }}"),
                               ("_brand_slogan.html", "{{ rt('Whole-class games for your board.') }}{{ sentence_gap() }}<span>"),
                               ("revival/_make_game.html", "</strong>{{ sentence_gap() }}{{ rt('Ask the chat assistant"),
                               ("revival/lesson_library.html", "{{ rt('No shared lessons yet.') }}{{ sentence_gap() }}<a "),
                               ("revival/send_lessons.html", "{{ rt('You have no lessons to send.') }}{{ sentence_gap() }}<a ")):
            with self.subTest(template=template):
                self.assertIn(pair, (APP / "templates" / template).read_text(encoding="utf-8"))
        # No template follows a looked-up sentence with a bare space and then more words or a link.
        bare = re.compile(r"""rt\('[^']*[.!?]'\) \}\}(?:</strong>)? +(?:\{\{ *rt\(|<a )""")
        for path in sorted((APP / "templates").rglob("*.html")):
            with self.subTest(template=str(path.relative_to(APP))):
                self.assertEqual([], bare.findall(path.read_text(encoding="utf-8")))


sys.path.insert(0, str(Path(__file__).resolve().parent))


class ServerPagesSentenceGapTests(unittest.TestCase):
    """The footer the server draws (sign-in, sign-up, About and the other server pages) in 國語 and in English."""

    def setUp(self):
        import test_security_remediation as fixtures
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_the_server_footer_joins_its_two_sentences_in_each_languages_way(self):
        for language, joined in (("zh-TW", ""), ("ja", ""), ("en", " "), ("ko", " ")):
            entries = book(language)
            expected = entries["Whole-class games for your board."] + joined + entries["Made by teachers."]
            with self.subTest(language=language):
                page = self.fx.anon.get("/login", query_string={"lang": language}).get_data(as_text=True)
                self.assertIn(f'<p class="footer-description">{expected}</p>', page)


if __name__ == "__main__":
    unittest.main()
