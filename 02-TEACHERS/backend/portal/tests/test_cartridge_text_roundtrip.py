"""Game cartridges (the owner's names, 6-7 Nov 2026): the text written back. Edit shows a saved cartridge as text,
so an unchanged Edit + Save must save the same cartridge: reading the written text gives back exactly the cartridge,
and the text does not change again. The cases are the ones the 7 Nov review found: topics that come back, bullets and
numbers at the start of a line, the word "-", an unknown language and commas inside answers.
"""
import importlib.util
import json
import random
import unittest
from pathlib import Path

PORTAL = Path(__file__).resolve().parents[1]
# The format module has no app dependencies: load it on its own, without the portal's configuration.
_SPEC = importlib.util.spec_from_file_location("cartridges_round_trip", PORTAL / "app/services/cartridges.py")
cartridges = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cartridges)
PROMPTS = json.loads((PORTAL / "app/services/data/cartridge_prompts.json").read_text(encoding="utf-8"))
SAMPLE = PROMPTS["sample"]


class RoundTripTests(unittest.TestCase):
    def assertRoundTrips(self, cart, msg=None):
        """The cartridge reads back from its own text unchanged, with nothing unread, and the text is stable."""
        text = cartridges.to_text(cart)
        result = cartridges.read_text(text)
        self.assertEqual(len(result["cartridges"]), 1, msg or text)
        self.assertEqual(result["cartridges"][0], cart, msg or text)
        self.assertEqual(result["unread"], [], msg or text)
        self.assertEqual(cartridges.to_text(result["cartridges"][0]), text, msg or text)
        return text

    def read(self, text):
        result = cartridges.read_text(text)
        self.assertEqual(len(result["cartridges"]), 1, text)
        return result["cartridges"][0]

    def test_the_sample_round_trips(self):
        cart = self.read(SAMPLE)
        text = self.assertRoundTrips(cart)
        self.assertIn("Touch your ___. | head | shoulders | knees | toes", text)
        self.assertIn("What do you see with? | eyes | ears | toes", text)
        self.assertEqual(cartridges.normalise(cart), cart)

    def test_the_template_names_the_pages_languages(self):
        """7 Nov re-review: the type-it-yourself template ignored the page's Words in and Meanings in. The page fills
        its {taught_line}{meanings_line} as it fills the prompt's format block."""
        template = PROMPTS["template"]
        self.assertEqual((template.count("{taught_line}"), template.count("{meanings_line}")), (1, 1))
        self.assertIn("\nAges: \n{taught_line}{meanings_line}WORDS: \n", template)
        for taught, meanings, codes in (("", "", ("en", "")), ("Taught in: 日本語\n", "Meanings in: 繁體中文\n", ("ja", "zh-TW")),
                                         ("", "Meanings in: 简体中文\n", ("en", "zh-Hans"))):
            result = cartridges.read_text(template.replace("{taught_line}", taught).replace("{meanings_line}", meanings))
            self.assertEqual(len(result["cartridges"]), 1, (taught, meanings))
            cart = result["cartridges"][0]
            self.assertEqual((cart["taught_in"], cart["meanings_in"]), codes)
            self.assertEqual((len(cart["cards"]), len(cart["sentences"]), len(cart["questions"])), (1, 1, 1))
            self.assertEqual(result["unread"], [], "every line of the filled template is read")

    def test_topics_that_come_back_keep_their_order(self):
        cart = self.read("GAME CARTRIDGE\nTitle: Order\nWORDS: Body\nhead\nWORDS: Actions\ntouch\nWORDS: Body\nknees\nWORDS\nhello\n"
                         "SENTENCES: Songs\nA ___. | a\nSENTENCES\nB.\nSENTENCES: Songs\nC ___. | c\nEND CARTRIDGE")
        self.assertEqual([(c["word"], c["group"]) for c in cart["cards"]],
                         [("head", "Body"), ("touch", "Actions"), ("knees", "Body"), ("hello", "")])
        self.assertEqual(cart["groups"], ["Body", "Actions", "Songs"])
        text = self.assertRoundTrips(cart)
        self.assertIn("WORDS: Body\nhead\nWORDS: Actions\ntouch\nWORDS: Body\nknees\nWORDS\nhello\n"
                      "SENTENCES: Songs\nA ___. | a\nSENTENCES\nB.\nSENTENCES: Songs\nC ___. | c\n", text,
                      "a topic line wherever the topic changes, so nothing moves")

    def test_bullets_numbers_and_the_word_minus_survive(self):
        words = [("-", "減", "➖"), ("-", "", ""), ("- -", "", ""), ("1. one", "一", ""), ("1.", "", ""), ("1)", "", ""),
                 ("(1)", "", ""), ("(1)a", "", ""), ("（2）b", "", ""), ("# hash", "", ""), ("• dot", "", ""),
                 ("- WORDS", "", ""), ("1. Title: Two", "", ""), ("* END", "", "")]
        cart = cartridges.normalise({
            "title": "Count", "cards": [{"word": w, "meaning": m, "emoji": e} for w, m, e in words],
            "sentences": [{"text": "3. 2. 1. Blast off!"}, {"text": "1) Stand up."}, {"text": "## Sing ___.", "fills": ["- la"]},
                          {"text": "- ___ -", "fills": ["-"]}],
            "questions": [{"q": "1. What comes first?", "answer": "one", "wrong": ["two"]},
                          {"q": "-", "answer": "minus", "wrong": ["- plus", "1. times"]}]})
        text = self.assertRoundTrips(cart)
        for line in ("- | 減 | ➖", "- 3. 2. 1. Blast off!", "- 1. What comes first? | one | two", "- | minus | - plus | 1. times",
                     "- - -", "- 1. Title: Two"):
            self.assertIn("\n" + line + "\n", text, "a line the reader would shorten gets a bullet of its own: " + line)
        self.assertIn("\n-\n", text, "a lone '-' needs no help")

    def test_pasted_lists_spreadsheets_and_doubled_bold_read_back_unchanged(self):
        """7 Nov re-review: a tab after a list mark, an empty spreadsheet cell and "****head****" (which kept one pair
        of marks, so Edit + Save changed the word) all read back from their own text."""
        cart = self.read("GAME CARTRIDGE\nTitle: Pasted\nMeanings in: 繁體中文\nWORDS\n1.\tapple | 蘋果 | 🍎\n(1)\tbanana\n•\tgrape\n"
                         "-\t乘\nhead\t\t🙂\n****knees**** | 膝蓋 | 🦵\n2**3**4\n***star***\nSENTENCES\n1.\tI like ___. | apples | bananas\n"
                         "QUESTIONS\n\t•\tWhich one is yellow? | banana | apple | grape\nEND CARTRIDGE")
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in cart["cards"]],
                         [("apple", "蘋果", "🍎"), ("banana", "", ""), ("grape", "", ""), ("-", "乘", ""), ("head", "", "🙂"),
                          ("knees", "膝蓋", "🦵"), ("234", "", ""), ("*star*", "", "")])
        self.assertEqual((cart["sentences"][0]["text"], cart["questions"][0]["q"]), ("I like ___.", "Which one is yellow?"))
        text = self.assertRoundTrips(cart)
        self.assertIn("\nhead |  | 🙂\n", text, "the empty meaning keeps its place between bars")
        self.assertIn("\nknees | 膝蓋 | 🦵\n", text)

    def test_the_final_reviews_lines_save_and_read_back_unchanged(self):
        """7 Nov final review: a list lined up with tabs, counting by hundreds, long decimals, numbered meanings,
        English ended with 。 and everyday words with 賴 or ライン save, and read back from their own text unchanged."""
        cart = self.read("GAME CARTRIDGE\nTitle: Final review\nMeanings in: 繁體中文\nWORDS\ncat\t\t貓\t🐱\ndog\t\t狗\t\t🐶\n"
                         "elephant\t大象\t\t🐘\nhead\t\t🙂\nchina | 1.瓷器 2.中國 | 🍽️\nrely | 依賴：depend on\n"
                         "SENTENCES\nCount by hundreds: 100–200–300–400–500–600–700–800–900–1000\nCount on: 998-999-1000-1001\n"
                         "This is my friend。He/She is kind。\nFINISH LINE: Sports Day\n微信是WeChat。\nスタートライン：start line\n"
                         "Pi is 3.14159265358979.\nQUESTIONS\nIs it red? | Yes。Red/blue | No\nWhat is √20000? | 141.42135623 | 150.12345678\n"
                         "Where is Taipei 101? | A.台灣 | B.日本 | C.香港\nEND CARTRIDGE")
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in cart["cards"][:4]],
                         [("cat", "貓", "🐱"), ("dog", "狗", "🐶"), ("elephant", "大象", "🐘"), ("head", "", "🙂")])
        self.assertEqual(cartridges.blocking(cartridges.checks(cart)), [], "nothing here stops a save")
        self.assertRoundTrips(cart)
        self.assertEqual(cartridges.normalise(cart), cart)

    def test_an_unknown_language_reads_the_same_every_time(self):
        result = cartridges.read_text("GAME CARTRIDGE\nTitle: L\nTaught in: Klingon\nMeanings in: Elvish\nWORDS\ncat\nEND CARTRIDGE")
        cart = result["cartridges"][0]
        self.assertEqual((cart["taught_in"], cart["meanings_in"]), ("en", ""))
        self.assertEqual([(p["field"], p["kind"]) for p in result["found"][0]],
                         [("taught_in", "unknown_language"), ("meanings_in", "unknown_language")])
        self.assertRoundTrips(cart)
        self.assertEqual(cartridges.normalise(cart), cart)
        thai = self.read("GAME CARTRIDGE\nTitle: L\nTaught in: Thai language\nMeanings in: 英文\nWORDS\nแมว | cat | 🐱\nEND CARTRIDGE")
        self.assertEqual((thai["taught_in"], thai["meanings_in"]), ("th", "en"))
        self.assertIn("\nTaught in: ไทย\nMeanings in: English\n", self.assertRoundTrips(thai), "written back by their own names")

    def test_commas_inside_answers_survive(self):
        cart = cartridges.normalise({
            "title": "Commas",
            "sentences": [{"text": "Say ___ to Miss Lin.", "fills": ["Good morning, Miss Lin"]}, {"text": "I count to ___.", "fills": ["1,000"]},
                          {"text": "I like ___.", "fills": ["apples, pears", "bananas"]}],
            "questions": [{"q": "Is it a cat?", "answer": "Yes, it is.", "wrong": ["No, it isn't."]},
                          {"q": "How many?", "answer": "1,000", "wrong": ["10,000"]},
                          {"q": "你喜歡什麼？", "answer": "蘋果", "wrong": ["香蕉、葡萄", "梨，桃"]}, {"q": "Open?", "answer": "yes"}]})
        text = self.assertRoundTrips(cart)
        self.assertIn("\nSay ___ to Miss Lin. | Good morning, Miss Lin\n", text)
        self.assertIn("\nIs it a cat? | Yes, it is. | No, it isn't.\n", text)
        self.assertIn("\nOpen? | yes\n", text)

    def test_any_saveable_cartridge_reads_back_unchanged(self):
        """Random cartridges from awkward pieces: every one that saves (nothing red) reads back from its own text."""
        pieces = ["-", "- -", "-x", "* star", "• dot", "# hash", "1.", "1. one", "1) one", "(1)", "(1)a", "（2）",
                  "3. 2. 1. Blast off!", "END", "end", "END CARTRIDGE", "GAME CARTRIDGE", "WORDS", "Words", "words: x", "QUIZ",
                  "quiz", "句型", "Title: Two", "Ages: 5", "NOTE: hi", "Taught in: x", "cat", "a cat", "Yes, it is.",
                  "No, it isn't.", "1,000", "ears, toes", "香蕉、葡萄", "頭", "What’s wrong?", "It's 3:00.", "A: B", "3 < 5",
                  "(a)", "a/b", "+ plus", "> quote", "?", "Mr. Smith", "ไทย", "  spaced  out  ", "tab\there"]
        groups, emoji = ["", "", "Body", "1. Start", "- dash", "Songs: 2", "END"], ["", "", "🙂", "6️⃣", "👋🏽"]
        languages = ["en", "zh-TW", "th", "", "Klingon", "Thai language", None]
        rng, saved = random.Random(7), 0
        for _ in range(1500):
            def pick():
                return rng.choice(pieces)
            found = []
            cart = cartridges.normalise({
                "title": rng.choice(["T", "1. Title", "END", "- x"]), "ages": rng.choice(["", "4–5"]),
                "taught_in": rng.choice(languages), "meanings_in": rng.choice(languages), "from": rng.choice(["", "Unit 3"]),
                "cards": [{"word": pick(), "meaning": rng.choice(["", pick()]), "emoji": rng.choice(emoji), "group": rng.choice(groups)}
                          for _ in range(rng.randint(0, 5))],
                "sentences": [{"text": rng.choice([pick(), pick() + " ___."]), "fills": [pick() for _ in range(rng.randint(0, 3))],
                               "group": rng.choice(groups)} for _ in range(rng.randint(0, 3))],
                "questions": [{"q": pick(), "answer": pick(), "wrong": [pick() for _ in range(rng.randint(0, 3))]}
                              for _ in range(rng.randint(0, 3))]}, found)
            self.assertEqual(cartridges.normalise(cart), cart, "normalising twice changes nothing")
            if cartridges.blocking(cartridges.checks(cart, found)):
                continue
            saved += 1
            self.assertRoundTrips(cart)
        self.assertGreater(saved, 100, "enough of them save to mean something")


if __name__ == "__main__":
    unittest.main()
