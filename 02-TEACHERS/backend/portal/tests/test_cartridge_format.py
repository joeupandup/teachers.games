"""Game cartridges (the owner's names, 6-7 Nov 2026): reading a chat tool's reply, the frozen shape
(cbg-cartridge/1), the checks before saving and the text written back. The sample is the design's real Middle Kindy
unit (Hats On 2A, Unit 3), written as the prompt asks (every fill and every wrong answer after its own bar); the
other cases are the ones the 7 Nov plan and the 7 Nov review reproduced against the drafts.
"""
import unittest
from pathlib import Path

import importlib.util

# The format module has no app dependencies: load it on its own, without the portal's configuration.
_SPEC = importlib.util.spec_from_file_location("cartridges_under_test", Path(__file__).resolve().parents[1] / "app/services/cartridges.py")
cartridges = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cartridges)

SAMPLE = """Sure! Here is your pack:
```
CONTENT PACK
Title: My body
Ages: 4–5
Meanings in: 繁體中文
From: Hats On 2A, Unit 3
WORDS: Body
head | 頭 | 🙂
shoulders | 肩膀 |
knees | 膝蓋 |
toes | 腳趾 | 🦶
hands | 手 | 👐
foot | 腳 | 🦶
tummy | 肚子 |
ear | 耳朵 | 👂
eyes | 眼睛 | 👀
legs | 腿 | 🦵
fingers | 手指 | 🖐️
mouth | 嘴巴 | 👄
WORDS: Actions
touch | 摸 | 👆
clap | 拍手 | 👏
WORDS: Numbers
six | 六 | 6️⃣
seven | 七 | 7️⃣
eight | 八 | 8️⃣
nine | 九 | 9️⃣
ten | 十 | 🔟
SENTENCES
Touch your ___. | head | shoulders | knees | toes
Clap your hands.
What’s wrong? My ___ hurts. | foot | tummy | ear | head
I have two eyes to see.
I have two legs to run.
I have ten fingers to count.
I have two ears to hear.
I have one mouth to say, “I like you.”
Baby has ___. | ten fingers | nine planes | eight boats | seven ducks | 6 pencils
QUESTIONS
What do you see with? | eyes | ears | toes
What do you hear with? | ears | eyes | knees
What do you count with? | fingers | ears | mouth
What do you run with? | legs | ears | eyes
How many eyes do you have? | two | one | ten
How many fingers do you have? | ten | two | six
Clap your ___! | hands | toes | ears
My tummy hurts. What hurts? | tummy | foot | ear
Seven ducks. How many? | seven | six | nine
What comes after eight? | nine | six | ten
NOTE: Lesson 4 has only pictures (people and clothes), so I left it out.
NOTE: The book writes “Baby has 6 pencils.” with a number. I kept it as printed.
END PACK
```
Let me know if you want more questions!"""


def kinds(problems):
    return [(p["where"], p["index"], p["kind"]) for p in problems]


def checked(data):
    found = []
    cart = cartridges.normalise(data, found)
    return cart, cartridges.checks(cart, found)


class ReadTextTests(unittest.TestCase):
    def test_the_real_sample_reads_whole(self):
        result = cartridges.read_text(SAMPLE)
        self.assertEqual(len(result["cartridges"]), 1)
        cart = result["cartridges"][0]
        self.assertEqual((cart["format"], cart["title"], cart["ages"], cart["meanings_in"], cart["from"], cart["taught_in"]),
                         ("cbg-cartridge/1", "My body", "4–5", "zh-TW", "Hats On 2A, Unit 3", "en"), "languages are kept as codes")
        self.assertEqual(cart["groups"], ["Body", "Actions", "Numbers"])
        self.assertEqual(len(cart["cards"]), 19)
        self.assertEqual(cart["cards"][0], {"word": "head", "meaning": "頭", "emoji": "🙂", "group": "Body"})
        self.assertEqual(cart["cards"][1]["emoji"], "", "a card without a picture keeps its word")
        self.assertEqual([c["emoji"] for c in cart["cards"] if c["group"] == "Numbers"], ["6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"])
        self.assertEqual(len(cart["sentences"]), 9)
        self.assertEqual(cart["sentences"][0], {"text": "Touch your ___.", "fills": ["head", "shoulders", "knees", "toes"], "group": ""})
        self.assertEqual(cart["sentences"][-1]["fills"][-1], "6 pencils")
        self.assertEqual(len(cart["questions"]), 10)
        self.assertEqual(cart["questions"][0], {"q": "What do you see with?", "answer": "eyes", "wrong": ["ears", "toes"]})
        self.assertEqual(len(result["notes"]), 2, "the chat tool's notes go to the teacher")
        self.assertEqual(result["unread"], [], "chatter before the header and after END is ignored, not reported")
        self.assertEqual(result["found"], [[]])

    def test_a_messy_reply_still_reads(self):
        text = """**GAME CARTRIDGE**
Title: Fruit
Ages: 6–7
VOCABULARY: Fruit
1. apple ｜ 蘋果 ｜ 🍎
- banana\t香蕉\t🍌
* **grape** | 葡萄 | grapes
句型
I like ＿＿. | apples, bananas
Can I have a __ please? | pear
QUIZ
(1) Which one is yellow? | banana | apple | grape
2) Red fruit? | apple | banana; grape
this line makes no sense
END"""
        result = cartridges.read_text(text)
        cart = result["cartridges"][0]
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in cart["cards"]],
                         [("apple", "蘋果", "🍎"), ("banana", "香蕉", "🍌"), ("grape", "葡萄", "")],
                         "full-width bars, tabs, numbering, bullets and bold; a word is not a picture")
        self.assertIn(("cards", 2, "not_a_picture"), kinds(result["found"][0]), "and the teacher is told")
        self.assertEqual([s["text"] for s in cart["sentences"]], ["I like ___.", "Can I have a ___ please?"])
        self.assertEqual(cart["questions"][0]["wrong"], ["apple", "grape"], "extra bars become more wrong answers")
        self.assertEqual(cart["questions"][1]["wrong"], ["banana", "grape"], "semicolons separate wrong answers too")
        self.assertEqual(result["unread"], [(14, "this line makes no sense")], "nothing is dropped silently")

    def test_several_cartridges_in_one_reply_are_split(self):
        text = "CONTENT PACK\nTitle: One\nWORDS\ncat | 貓\nEND PACK\nCONTENT PACK\nTitle: Two\nWORDS\ndog | 狗\nEND PACK"
        self.assertEqual([c["title"] for c in cartridges.read_text(text)["cartridges"]], ["One", "Two"])
        no_header = cartridges.read_text("Title: Three\nWORDS\nsun | 太陽")["cartridges"]
        self.assertEqual([c["title"] for c in no_header], ["Three"], "a reply that starts at Title still reads")
        two_titles = cartridges.read_text("Title: A\nWORDS\ncat\nTitle: B\nWORDS\ndog")["cartridges"]
        self.assertEqual([(c["title"], [x["word"] for x in c["cards"]]) for c in two_titles], [("A", ["cat"]), ("B", ["dog"])],
                         "a second Title line starts a second cartridge")
        self.assertEqual(cartridges.read_text("Hello, how can I help?")["cartridges"], [])

    def test_markers_count_only_in_capitals_from_closed_lists(self):
        text = "GAME CARTRIDGE\nTitle: Story\nWORDS\nend\nsix pack\nquiz\nWord\ncartridge\nSENTENCES\nEnd of story.\nThe end.\nEND OF STORY\nEND CARTRIDGE"
        cart = cartridges.read_text(text)["cartridges"]
        self.assertEqual(len(cart), 1, "'six pack' and 'cartridge' never start another one")
        self.assertEqual([c["word"] for c in cart[0]["cards"]], ["end", "six pack", "quiz", "Word", "cartridge"],
                         "a lower-case 'end' or 'quiz' is a word, not a marker or a header")
        self.assertEqual([s["text"] for s in cart[0]["sentences"]], ["End of story.", "The end.", "END OF STORY"])

    def test_each_fill_and_each_wrong_answer_stands_after_its_own_bar(self):
        """7 Nov review: commas split answers ("No, it isn't." became "No" and "it isn't."). Only bars separate them."""
        text = """GAME CARTRIDGE
Title: Commas
SENTENCES
Say ___ to Miss Lin. | Good morning, Miss Lin
I like ___. | apples; bananas
I see ___. | a cat；a dog
QUESTIONS
Is it a cat? | Yes, it is. | No, it isn't.
How many? | 1,000 | 10,000 | 100
Which one is red? | apple | banana | grape |
你喜歡什麼？ | 蘋果 | 香蕉、葡萄
Which one is yellow? | banana | apple; pear | grape
END CARTRIDGE"""
        result = cartridges.read_text(text)
        cart = result["cartridges"][0]
        self.assertEqual([s["fills"] for s in cart["sentences"]], [["Good morning, Miss Lin"], ["apples", "bananas"], ["a cat", "a dog"]],
                         "a fill keeps its comma; one field alone may still list several with semicolons")
        self.assertEqual([(q["answer"], q["wrong"]) for q in cart["questions"]],
                         [("Yes, it is.", ["No, it isn't."]), ("1,000", ["10,000", "100"]), ("apple", ["banana", "grape"]),
                          ("蘋果", ["香蕉、葡萄"]), ("banana", ["apple; pear", "grape"])],
                         "never split on commas, and a closing bar adds no empty answer")
        self.assertEqual(result["unread"], [])
        problems = cartridges.checks(cart, result["found"][0])
        self.assertEqual([(p["where"], p["index"], p["field"], p["level"]) for p in problems if p["kind"] == "semicolon_in_list"],
                         [("questions", 4, "wrong", "red")], "beside other fields a semicolon is not a list: the teacher fixes it")
        self.assertNotIn("separator_in_field", [p["kind"] for p in problems], "it is asked about as a list, not as a | or a tab")

    def test_one_answer_or_several_is_asked_not_guessed(self):
        """A list of one item with a comma (the first prompt's "ears, toes") gets advice; a sentence or a number never."""
        text = """GAME CARTRIDGE
Title: Lists
SENTENCES
I like ___. | apples, bananas
Say ___. | Good morning, Miss Lin.
I can count to ___. | 1,000
QUESTIONS
What do you see with? | eyes | ears, toes
Is it a cat? | Yes, it is. | No, it isn't.
How many? | 100 | 1,000
你喜歡什麼？ | 蘋果 | 香蕉、葡萄
What do you hear with? | ears | eyes | toes, knees
END CARTRIDGE"""
        result = cartridges.read_text(text)
        problems = cartridges.checks(result["cartridges"][0], result["found"][0])
        self.assertEqual([(p["where"], p["index"], p["field"], p["level"]) for p in problems if p["kind"] == "maybe_list"],
                         [("questions", 0, "wrong", "amber"), ("questions", 3, "wrong", "amber"), ("sentences", 0, "fills", "amber")])
        self.assertEqual(cartridges.blocking(problems), [], "advice only: one answer may hold a comma")
        self.assertIn("maybe_list", cartridges.AMBER)

    def test_short_answers_with_a_comma_are_one_answer(self):
        """7 Nov re-review: ordinary yes/no answers ("Yes, it is | No, it isn't") were asked "one answer, or several?"."""
        text = """GAME CARTRIDGE
Title: Short answers
SENTENCES
Say ___ to Miss Lin. | Good morning, Miss Lin
I like ___. | apples, bananas
Touch your ___. | ears, toes
我喜歡___。 | 香蕉、葡萄
QUESTIONS
Is it a cat? | Yes, it is | No, it isn't
Do you like dogs? | Yes, I do | No, I don't
How are you? | Fine, thank you | Hello, I am Tom
ねこですか？ | はい、そうです | いいえ、ちがいます
這是貓嗎？ | 對，是貓 | 不，是狗
What do you see with? | eyes | ears, toes
END CARTRIDGE"""
        result = cartridges.read_text(text)
        problems = cartridges.checks(result["cartridges"][0], result["found"][0])
        self.assertEqual([(p["where"], p["index"]) for p in problems if p["kind"] == "maybe_list"],
                         [("questions", 5), ("sentences", 1), ("sentences", 2), ("sentences", 3)],
                         "a wrong answer shaped like its right answer is one answer; a fill of single words is a list")

    def test_code_fences_are_never_words(self):
        text = "Here it is:\n```text\nGAME CARTRIDGE\nTitle: Fence\nWORDS\ncat | 貓\n```markdown\ndog | 狗\n  ```\nEND CARTRIDGE\n```"
        result = cartridges.read_text(text)
        self.assertEqual([c["word"] for c in result["cartridges"][0]["cards"]], ["cat", "dog"], "```text is a fence, not a word")
        self.assertEqual(result["unread"], [])

    def test_a_bullet_needs_text_after_it(self):
        text = "GAME CARTRIDGE\nTitle: Maths\nWORDS\n- | 減 | ➖\n-\t乘\n- plus | 加 | ➕\n+ | 加\n(1)\nEND CARTRIDGE"
        result = cartridges.read_text(text)
        self.assertEqual([(c["word"], c["meaning"]) for c in result["cartridges"][0]["cards"]],
                         [("-", "減"), ("-", "乘"), ("plus", "加"), ("+", "加"), ("(1)", "")],
                         "a mark followed by a separator (a tab too) or by nothing is the word itself; '- plus' is a bullet")
        self.assertEqual(result["unread"], [])

    def test_a_tab_after_a_number_or_a_round_bullet_goes_with_it(self):
        """7 Nov re-review: Word, Pages and TextEdit put a tab after a list mark, and "1.\\tapple" gave the word "1."."""
        text = ("GAME CARTRIDGE\nTitle: Fruit\nMeanings in: 繁體中文\nWORDS\n1.\tapple | 蘋果 | 🍎\n(1)\tbanana | 香蕉\n•\tgrape\n"
                "2)\tpear\t梨\t🍐\n-\t乘\n*\t星\n#\t井\nQUESTIONS\n\t•\tWhich one is yellow? | banana | apple | grape\nEND CARTRIDGE")
        result = cartridges.read_text(text)
        cart = result["cartridges"][0]
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in cart["cards"]],
                         [("apple", "蘋果", "🍎"), ("banana", "香蕉", ""), ("grape", "", ""), ("pear", "梨", "🍐"),
                          ("-", "乘", ""), ("*", "星", ""), ("#", "井", "")],
                         "a number or a round bullet goes with its tab; '-', '*' and '#' before a tab are words")
        self.assertEqual(cart["questions"], [{"q": "Which one is yellow?", "answer": "banana", "wrong": ["apple", "grape"]}])
        self.assertEqual(result["unread"], [])

    def test_an_empty_spreadsheet_cell_stays_an_empty_field(self):
        """7 Nov re-review: two tabs in a row read as one, so "head\\t\\t🙂" gave the meaning 🙂 and no picture. 7 Nov
        final review: reading every tab as a cell then lost the meaning and the picture of a list lined up with tabs
        ("cat\\t\\t貓\\t🐱" gave "cat" alone), so only an empty meaning before a picture keeps its own cell."""
        text = ("GAME CARTRIDGE\nTitle: Sheet\nMeanings in: 繁體中文\nWORDS\nhead\t\t🙂\nknees\t膝蓋\t\nfoot\t腳\t🦶\nhand \t \t👋\n"
                "toes | | 🦶\nQUESTIONS\nWhat do you see with?\teyes\t\tears\nEND CARTRIDGE")
        result = cartridges.read_text(text)
        cart = result["cartridges"][0]
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in cart["cards"]],
                         [("head", "", "🙂"), ("knees", "膝蓋", ""), ("foot", "腳", "🦶"), ("hand", "", "👋"), ("toes", "", "🦶")])
        self.assertEqual(cart["questions"][0]["wrong"], ["ears"], "question and sentence lines read as before")
        self.assertNotIn("not_a_picture", [p["kind"] for p in result["found"][0]])
        self.assertEqual(result["unread"], [])
        lined_up = cartridges.read_text("GAME CARTRIDGE\nTitle: Zoo\nMeanings in: 繁體中文\nWORDS\ncat\t\t貓\ncat\t\t貓\t🐱\n"
                                        "dog\t\t狗\t\t🐶\nelephant\t大象\t\t🐘\nEND CARTRIDGE")
        self.assertEqual([(c["word"], c["meaning"], c["emoji"]) for c in lined_up["cartridges"][0]["cards"]],
                         [("cat", "貓", ""), ("cat", "貓", "🐱"), ("dog", "狗", "🐶"), ("elephant", "大象", "🐘")],
                         "any other run of tabs is one separator, as in a list lined up with tabs")
        self.assertEqual((lined_up["found"], lined_up["unread"]), ([[]], []), "nothing is cut and every picture is one")

    def test_doubled_bold_marks_are_all_removed(self):
        """7 Nov re-review: "****head****" kept one pair, so Edit + Save changed the word."""
        words = cartridges.read_text("GAME CARTRIDGE\nTitle: Bold\nWORDS\n****head**** | 頭 | 🙂\n2**3**4\n***head***\n**a****b**\n"
                                     "END CARTRIDGE")
        self.assertEqual([c["word"] for c in words["cartridges"][0]["cards"]], ["head", "234", "*head*", "ab"],
                         "'2**3**4' and '***head***' read as before")

    def test_hidden_characters_are_named_on_their_own_line(self):
        """7 Nov re-review: hidden characters on the Ages, Taught in, Meanings in or From line were reported on the
        Title line, and on a topic line they were removed with no note."""
        text = ("GAME CARTRIDGE\nTitle: Clean\nAges: 4\u202e-5\nTaught in: Eng\u202elish\nMeanings in: 繁體\u202e中文\nFrom: Unit\u202e 3\n"
                "WORDS: Ani\u202emals\ncat | 貓\nWORDS: Pe\U000E0041ts\ndog | 狗\nWO\u202eRDS\nbird | 鳥\nEND CARTRIDGE")
        result = cartridges.read_text(text)
        cart = result["cartridges"][0]
        self.assertEqual((cart["ages"], cart["taught_in"], cart["meanings_in"], cart["from"], cart["groups"]),
                         ("4-5", "en", "zh-TW", "Unit 3", ["Animals", "Pets"]))
        self.assertEqual([(p["where"], p["field"], p["kind"]) for p in result["found"][0]],
                         [("title", "ages", "hidden_characters"), ("title", "taught_in", "hidden_characters"),
                          ("title", "meanings_in", "hidden_characters"), ("title", "from", "hidden_characters"),
                          ("title", "group", "hidden_characters")],
                         "each line is named once; a section line without a topic changes nothing the teacher wrote")
        titled = cartridges.read_text("GAME CARTRIDGE\nTitle: Cl\u202eean\nWORDS\ncat\nEND CARTRIDGE")
        self.assertEqual([(p["field"], p["kind"]) for p in titled["found"][0]], [("title", "hidden_characters")])
        self.assertEqual(cartridges.normalise({"title": "T", "_hidden_head": True}), cartridges.normalise({"title": "T"}),
                         "only read_text's own list names lines")


class NormaliseTests(unittest.TestCase):
    def test_nothing_is_cut_silently(self):
        cart, problems = checked({
            "title": "Bad‮title\u0000 " + "x" * 300, "ages": "4–5",
            "cards": [{"word": "cat​", "meaning": "貓", "emoji": "🐱", "group": "Animals"}] + [{"word": f"w{i}"} for i in range(250)],
            "sentences": [{"text": "A __ b", "fills": ["x"] * 3 + [f"f{i}" for i in range(20)]}, {"text": "   "}],
            "questions": [{"q": "Q?", "answer": "a", "wrong": ["b", "b", "", "c", "d", "e", "f", "g"]}, {"q": "No wrong?", "answer": "a", "wrong": []}],
        })
        self.assertTrue(cart["title"].startswith("Badtitle x"), "bidi and control characters are gone")
        self.assertEqual(len(cart["title"]), 309, "a long title is kept whole")
        self.assertIn(("title", 0, "over_limit"), kinds(problems), "and stops the save")
        self.assertIn(("title", 0, "hidden_characters"), kinds(problems))
        self.assertEqual(cart["cards"][0]["word"], "cat", "zero-width spaces are gone")
        self.assertEqual(len(cart["cards"]), 251)
        self.assertIn(("title", 0, "too_many"), kinds(problems), "251 cards cannot be saved")
        self.assertEqual(cart["sentences"][0]["fills"], ["x", "f0", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10"])
        self.assertIn(("sentences", 0, "cut"), kinds(problems), "the first 12 fills are kept, and the teacher is told")
        self.assertEqual(len(cart["sentences"]), 1, "an empty sentence is not a sentence")
        self.assertEqual(cart["questions"][0]["wrong"], ["b", "c", "d", "e", "f"], "at most five wrong answers, without repeats")
        self.assertEqual(cart["questions"][1], {"q": "No wrong?", "answer": "a", "wrong": []}, "kept, not dropped")
        self.assertIn(("questions", 1, "no_wrong_answers"), kinds(problems))
        self.assertTrue(all(p["level"] == ("red" if p["kind"] in cartridges.RED else "amber") for p in problems))

    def test_pictures_keep_their_joiners_and_words_are_not_pictures(self):
        cards = [{"word": w, "emoji": e} for w, e in (("family", "👨‍👩‍👧"), ("wave", "👋🏽"), ("flag", "🇹🇼"),
                 ("rainbow", "🏳️‍🌈"), ("ten", "🔟"), ("six", "6️⃣"), ("fruit", "🍎🍌🍇"), ("wow", "!!!"), ("home", "A"),
                 ("scotland", "🏴\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F"), ("melt", "\U0001FAE0"))]
        cart, problems = checked({"title": "Pictures", "cards": cards})
        self.assertEqual([c["emoji"] for c in cart["cards"]],
                         ["👨‍👩‍👧", "👋🏽", "🇹🇼", "🏳️‍🌈", "🔟", "6️⃣", "", "", "",
                          "🏴\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F", "\U0001FAE0"],
                         "one picture each, the same answer on every Python")
        self.assertEqual([i for _, i, kind in kinds(problems) if kind == "not_a_picture"], [6, 7, 8])

    def test_languages_are_codes_and_unknown_names_are_flagged(self):
        for name, code in (("繁體中文", "zh-TW"), ("國語", "zh-TW"), ("Traditional Chinese", "zh-TW"), ("简体中文", "zh-Hans"),
                           ("日本語", "ja"), ("Русский", "ru"), ("Bahasa Melayu", "ms"), ("none", ""), ("", ""),
                           ("Thai language", "th"), ("English Language", "en"), ("國語文", "zh-TW"), ("英語", "en"), ("英文", "en"),
                           ("日文", "ja"), ("韓語", "ko"), ("韩文", "ko"), ("俄文", "ru"), ("西班牙語", "es"), ("泰文", "th"),
                           ("馬來語", "ms"), ("越南文", "vi")):
            self.assertEqual(cartridges.normalise({"title": "L", "meanings_in": name})["meanings_in"], code, name)
        cart, problems = checked({"title": "L", "meanings_in": "Klingon"})
        self.assertEqual(cart["meanings_in"], "")
        self.assertIn(("title", 0, "unknown_language"), kinds(problems))
        self.assertEqual(cartridges.normalise({"title": "L"})["taught_in"], "en", "words are English unless the cartridge says")
        cart, problems = checked({"title": "L", "taught_in": "Klingon", "meanings_in": "中文"})
        self.assertEqual((cart["taught_in"], cart["meanings_in"]), ("en", ""), "an unknown name reads as no language given")
        self.assertEqual([(p["field"], p["detail"]) for p in problems if p["kind"] == "unknown_language"],
                         [("taught_in", "Klingon"), ("meanings_in", "中文")], "and the teacher is told; 中文 alone names no script")

    def test_normalising_twice_changes_nothing(self):
        junk = "".join(chr(0xE0000 + ord(ch)) for ch in "x.com/a") + "\U000E007F"
        for data in ({"title": "L", "taught_in": "Klingon", "meanings_in": "Elvish"}, {"title": "L", "taught_in": 5},
                     {"title": "L", "taught_in": "Thai language", "meanings_in": "英文"},
                     {"title": " Bad\u202e title\u0000", "cards": [{"word": "cat\u200b", "emoji": "🏴" + junk}, {"word": "  "}],
                      "sentences": [{"text": "A ____ b", "fills": ["x", "x", "", "y" * 70]}],
                      "questions": [{"q": "Q?", "answer": "a", "wrong": ["b"] * 9 + [f"w{i}" for i in range(9)]}]},
                     cartridges.read_text(SAMPLE)["cartridges"][0]):
            once = cartridges.normalise(data)
            self.assertEqual(cartridges.normalise(once), once, data)

    def test_tag_characters_carry_no_hidden_text(self):
        """7 Nov review: tag characters after 🏴 spelled a link that no check could see."""
        def tags(text):
            return "".join(chr(0xE0000 + ord(ch)) for ch in text) + "\U000E007F"
        hidden = tags("line.me/ti/p/abc123")
        cart, problems = checked({"title": "T", "cards": [{"word": "cat🏴" + hidden, "meaning": "貓🏴" + hidden, "emoji": "🏴" + hidden}],
                                  "questions": [{"q": "Q?", "answer": "a", "wrong": ["b🏴" + hidden]}]})
        card = cart["cards"][0]
        self.assertEqual((card["word"], card["meaning"], card["emoji"], cart["questions"][0]["wrong"]), ("cat🏴", "貓🏴", "🏴", ["b🏴"]))
        self.assertEqual(sorted((p["where"], p["field"]) for p in problems if p["kind"] == "hidden_characters"),
                         [("cards", "emoji"), ("cards", "meaning"), ("cards", "word"), ("questions", "wrong")])
        read = cartridges.read_text(f"GAME CARTRIDGE\nTitle: T\nWORDS\ncat🏴{hidden} | 貓\nEND CARTRIDGE")
        self.assertEqual(read["cartridges"][0]["cards"][0]["word"], "cat🏴")
        self.assertIn(("cards", 0, "hidden_characters"), kinds(read["found"][0]))
        for name, code in (("Scotland", "gbsct"), ("England", "gbeng"), ("Wales", "gbwls"), ("California", "usca")):
            cart, problems = checked({"title": "Flags", "cards": [{"word": name, "emoji": "🏴" + tags(code)}]})
            self.assertEqual(cart["cards"][0]["emoji"], "🏴" + tags(code), name)
            self.assertEqual(problems, [], name)
        for odd in (tags("GBSCT"), tags("gbsctxx"), tags("gb"), tags("gb sct")):
            cart, problems = checked({"title": "Flags", "cards": [{"word": "flag", "emoji": "🏴" + odd}]})
            self.assertEqual((cart["cards"][0]["emoji"], kinds(problems)), ("🏴", [("cards", 0, "hidden_characters")]),
                             "only small letters and digits, three to six of them, make a flag")

    def test_only_text_is_accepted(self):
        cart, problems = checked({"title": 5, "cards": "cat", "questions": [{"q": "Q?", "answer": "a", "wrong": "b"}]})
        self.assertEqual((cart["title"], cart["cards"]), ("", []))
        self.assertEqual(sorted({kind for _, _, kind in kinds(problems) if kind == "bad_value"}), ["bad_value"])
        self.assertTrue(cartridges.blocking(problems))

    def test_groups_are_unique(self):
        cart, problems = checked({"title": "G", "cards": [{"word": f"w{i}", "group": f"g{i % 30}"} for i in range(60)]})
        self.assertEqual(len(cart["groups"]), 30)
        self.assertEqual(len(set(cart["groups"])), 30)
        self.assertIn(("title", 0, "too_many"), kinds(problems), "more than 20 topics cannot be saved")
        self.assertTrue(all(card["group"] in cart["groups"] for card in cart["cards"]))


class CheckTests(unittest.TestCase):
    def test_the_checks_that_matter_for_young_classes(self):
        cart = {"title": "Check", "ages": "4–5", "meanings_in": "繁體中文",
                "cards": [{"word": "cat", "meaning": "猫"}, {"word": "dog", "meaning": ""}, {"word": "Cat", "meaning": "貓"}],
                "sentences": [{"text": "I see a ___."}, {"text": "No gap here.", "fills": ["x"]}, {"text": "A ___ and a ___.", "fills": ["x"]}],
                "questions": [{"q": "Which one says meow when it is very hungry today?", "answer": "cat", "wrong": ["dog", "Cat"]},
                              {"q": "Which barks?", "answer": "dog", "wrong": ["hamster"]}]}
        _, problems = checked(cart)
        found = kinds(problems)
        self.assertIn(("questions", 0, "too_long"), found, "ages 4-5: at most six words")
        self.assertIn(("questions", 0, "answer_also_wrong"), found)
        self.assertIn(("questions", 1, "new_words"), found, "hamster is not in this cartridge")
        self.assertIn(("sentences", 0, "gap_without_fills"), found)
        self.assertIn(("sentences", 1, "fills_without_gap"), found)
        self.assertIn(("sentences", 2, "more_than_one_gap"), found)
        self.assertIn(("cards", 1, "no_meaning"), found)
        self.assertIn(("cards", 2, "duplicate"), found, "Cat and cat are the same word")
        simplified = [p for p in problems if p["kind"] == "simplified"]
        self.assertEqual([(p["index"], p["detail"]) for p in simplified], [(0, "猫→貓")], "the Traditional form is named")
        self.assertEqual([(p["kind"], p["index"], p["detail"]) for p in checked({**cart, "meanings_in": "简体中文"})[1]
                          if p["kind"] in ("simplified", "traditional")], [("traditional", 2, "貓→猫")], "and the other way round")
        trad = checked({"title": "T", "meanings_in": "简体中文", "cards": [{"word": "head", "meaning": "頭"}]})[1]
        self.assertEqual([(p["kind"], p["detail"]) for p in trad], [("traditional", "頭→头")])
        common = checked({"title": "C", "meanings_in": "繁體中文", "cards": [{"word": "after", "meaning": "以後"},
                         {"word": "Taiwan", "meaning": "台灣"}, {"word": "inside", "meaning": "裡面"}]})[1]
        self.assertEqual([p for p in common if p["kind"] == "simplified"], [], "后, 台, 里 and 面 are good Traditional too")
        none = checked({"title": "N", "cards": [{"word": "cat"}]})[1]
        self.assertNotIn("no_meaning", [p["kind"] for p in none], "a cartridge without meanings asks for none")

    def test_links_contacts_and_tags_never_save_but_maths_does(self):
        for where, data in (("title", {"title": "visit example.com"}), ("from", {"title": "T", "from": "www.x.com"}),
                            ("meaning", {"title": "T", "cards": [{"word": "w", "meaning": "see https://example.com"}]}),
                            ("wrong", {"title": "T", "questions": [{"q": "Q?", "answer": "a", "wrong": ["me@example.com"]}]}),
                            ("fill", {"title": "T", "sentences": [{"text": "Go ___", "fills": ["www.x.com"]}]}),
                            ("phone", {"title": "T", "cards": [{"word": "call 0912 345 678"}]}),
                            ("intl", {"title": "T", "cards": [{"word": "+886 2 2345 6789"}]}),
                            ("handle", {"title": "T", "cards": [{"word": "LINE ID: teacher"}]}),
                            ("script", {"title": "T", "cards": [{"word": "javascript:alert(1)"}]}),
                            ("tag", {"title": "T", "cards": [{"word": "<b>bold</b>"}]}),
                            ("unclosed", {"title": "T", "cards": [{"word": "<img src=x onerror=alert(1)"}]}),
                            ("wide", {"title": "T", "cards": [{"word": "ｗｗｗ．ｅｘａｍｐｌｅ．ｃｏｍ"}]})):
            _, problems = checked({"cards": [{"word": "x"}], **data})
            self.assertTrue(cartridges.blocking(problems), where)
        for maths in ("3 < 5 and 6 > 4", "1 2 3 4 5 6 7 8 9 10, here I come!", "2025-2026 school year", "x<y? No: x < y"):
            _, problems = checked({"title": "Maths", "sentences": [{"text": maths}]})
            self.assertEqual([p["kind"] for p in cartridges.blocking(problems) if p["kind"] in ("markup", "link_or_contact")],
                             [] if maths != "x<y? No: x < y" else ["markup"], maths)
        self.assertEqual([p["kind"] for p in cartridges.blocking(checked({})[1])], ["no_title", "empty"])

    def test_links_in_chinese_text_short_links_and_messaging_ids_never_save(self):
        """7 Nov review: \\b never falls between a Chinese character and a letter, and short links, dotted phone
        numbers and messaging labels passed."""
        for value in ("請看example.com", "歌曲請看youtube.com/watch?v=abc", "看bit.ly/abc", "請看example.com的影片", "請看-example.com",
                      "看ｅｘａｍｐｌｅ．ｃｏｍ", "youtu.be/abc", "lin.ee/abc", "line.me", "line.me/ti/p/abc", "reurl.cc/abc",
                      "ppt.cc/abc", "pse.is/abc", "forms.gle/abc", "goo.gl/abc", "t.me/abc", "wa.me/886912345678", "name.ai/x",
                      "song.to/abc", "0912.345.678", "0903.123.456", "微信：teacher123", "微信號 abc_123", "我的微信號是 abc123",
                      "LINE ID abc123", "加LINE：abc123", "加我LINE abc123", "Line: @teacher", "請加@teacher", "IG: teacher_lin",
                      "FB: teacher.lin", "我的FB：teacher.lin", "WeChat ID: abc", "看javascript:alert(1)", "data:text/html,<p>",
                      "DATA:image/png;base64,AAAA", "data:,Hello"):
            for data in ({"title": "T", "cards": [{"word": value}]},
                         {"title": "T", "questions": [{"q": "Q?", "answer": "a", "wrong": [value]}]}):
                _, problems = checked(data)
                self.assertIn("link_or_contact", [p["kind"] for p in cartridges.blocking(problems)], value)

    def test_data_big_numbers_and_book_numbers_save(self):
        """7 Nov review: "data:" alone, a round number and an ISBN were red."""
        for value in ("Collect data: ask five friends.", "One billion is 1000000000.", "Ten billion is 10000000000.",
                      "ISBN 9789861234567", "Class is at 9 a.m./p.m.", "e.g., cats and dogs", "A big: small game",
                      "Draw a line: from A to B.", "Draw a line identical to this one.", "Streamline ideas.", "LINE is an app.",
                      "We like the big dog.", "The @ sign", "Fig: a fruit"):
            _, problems = checked({"title": "T", "sentences": [{"text": value}]})
            self.assertEqual([p["kind"] for p in cartridges.blocking(problems)], [], value)
        for value in ("1234567890", "0912345678", "+886 912 345 678", "1000000001", "97898612345678"):
            _, problems = checked({"title": "T", "sentences": [{"text": value}]})
            self.assertIn("link_or_contact", [p["kind"] for p in cartridges.blocking(problems)], "other long numbers stay red: " + value)

    def assertContact(self, values, red):
        """Each value as a word, a wrong answer and a sentence: red (a link or a contact) or saved."""
        for value in values:
            for data in ({"title": "T", "cards": [{"word": value}]},
                         {"title": "T", "questions": [{"q": "Q?", "answer": "a", "wrong": [value]}]},
                         {"title": "T", "sentences": [{"text": value}]}):
                kinds_found = [p["kind"] for p in cartridges.blocking(checked(data)[1])]
                if red:
                    self.assertIn("link_or_contact", kinds_found, value)
                else:
                    self.assertEqual(kinds_found, [], value)

    def test_messaging_ids_the_classes_write_never_save(self):
        """7 Nov re-review: LINE in capitals before 是 or a colon, 微信是, 加 WeChat, QQ numbers and the apps' names in
        the classes' own scripts passed. 7 Nov final review: everyday words with 賴 (and the surname), katakana words
        ending in ライン, titles all in capitals and an app's own name after 是 were red."""
        self.assertContact(("我的LINE是 teacher_lin", "LINE：teacher_lin", "LINE帳號：teacher_lin", "LINE ID是abc123", "我的微信是 lin_2026",
                            "加WeChat abc123", "QQ：12345678", "QQ号: 87654321", "臉書：teacher.lin", "賴：abc123", "카톡: teacher01",
                            "카카오톡 ID: teacher01", "ラインID: teacher01", "ไลน์: teacher01", "Zalo: teacher_lin", "ВК: teacher_lin",
                            "VK: teacher", "Телеграм: teacher_lin", "ＬＩＮＥ：teacher_lin", "加賴：abc123", "我的賴：abc123",
                            "ライン：teacher01", "微信是 wechat_lin", "fb是 facebook.lin"), red=True)
        self.assertContact(("LINE is an app.", "A big: small game", "那個big是 large的意思", "online是 網路上", "The QQ candy is chewy.",
                            "我的名字是 Tom", "Draw a line: from A to B.", "賴：你好嗎？", "微信是一種通訊軟體。", "LINE是一個app。",
                            "依賴：depend on", "信賴：trust", "耍賴：cheat", "無賴：rascal", "小賴：Hello", "FINISH LINE: Sports Day",
                            "スタートライン：start line", "ゴールライン：goal line", "微信是WeChat。", "臉書是Facebook",
                            "IG是Instagram的簡稱。"), red=False)

    def test_local_phone_and_link_forms_never_save_but_years_and_counting_do(self):
        """7 Nov re-review: dashes from a Chinese or Japanese keyboard, dotted Chinese mobiles, Russian and US numbers,
        .рф and 。 for a dot passed. 7 Nov final review: counting by hundreds and long decimals were then red as US and
        Chinese numbers, a list's numbered or lettered answers before 中國, 台灣 or 香港 as addresses, and English
        sentences ended with 。 as links."""
        self.assertContact(("電話：02–2345–6789", "090−1234−5678", "090ー1234ー5678", "138.1234.5678", "8 (912) 345-67-89",
                            "8-912-345-67-89", "555-123-4567", "школа.рф/урок", "學校.台灣", "example。com", "0912。345。678",
                            "1。0912345678", "1-555-123-4567", "138 1234-5678", "13812345678", "school.台灣"), red=True)
        self.assertContact(("2025–2026 school year", "コーヒーを飲みます。", "Scores: 160 140 120 80", "100 200 300 400",
                            "Count by hundreds: 100 200 300 400", "Score 100-200-300", "I am 8. 912 345 67 89", "2026。11。07",
                            "我去過很多地方。香港、台灣、日本。",
                            "Count by hundreds: 100–200–300–400–500–600–700–800–900–1000", "Count on: 998-999-1000-1001",
                            "250-500-750-1000", "Count by 50: 850-900-950-1000", "200-400-600-800-1000-1200",
                            "Skip count by 5: 985-990-995-1000", "141.42135623", "150.12345678",
                            "1.瓷器 2.中國", "1.台灣 2.台灣的", "A.台灣 B.日本", "答案是 B.香港", "選項：1．台灣 2．香港", "1．香港",
                            "This is my friend。He/She is kind。", "Yes。Red/blue", "I live in the UK。UK is cold.",
                            "I like cats。He/she likes dogs。", "Good morning。Good/bad", "Look at the net。Net is useful."), red=False)
        result = cartridges.read_text("GAME CARTRIDGE\nTitle: Countries\nMeanings in: 繁體中文\nWORDS\nchina | 1.瓷器 2.中國 | 🍽️\n"
                                      "Taiwan | 1.台灣 2.台灣的 | 🇹🇼\nQUESTIONS\nIs it red? | Yes。Red/blue | No\nEND CARTRIDGE")
        self.assertEqual(cartridges.blocking(cartridges.checks(result["cartridges"][0], result["found"][0])), [],
                         "numbered meanings and an answer ended with 。 save")

    def test_book_numbers_and_long_decimals_are_not_phones(self):
        """7 Nov re-review: an ISBN-10 and digits after a decimal point were red as phone numbers. 7 Nov final review:
        a phone right after a list's number ("1.0912-345-678") or right after an ISBN then saved."""
        self.assertContact(("ISBN 0194402048", "ISBN-10: 9861234567", "ISBN 019440204X", "ISBN 0-19-440204-8", "ISBN 978-986-123-456-7",
                            "Pi is 3.14159265358979", "Pi is 3.14159265358", "The answer is 0.000001234", "3.14159265358979",
                            "0.000001234", "3,14159265358979", "0.000 001 234", "1.000.000.000", "ISBN 0194402048 2nd edition"),
                           red=False)
        self.assertContact(("Call me.0912345678", "0912.345.678", "1234567890", "1.5 and 0912345678", "ISBN 0194402048 call 0912345678",
                            "1.0912-345-678", "2.02-2345-6789", "1.138 1234 5678", "１．0912-345-678", "Room 3.0912 345 678",
                            "ISBN 9789861234567 02-2345-6789", "ISBN 0194402048 02 2345 6789", "ISBN 0194402048 0912 345 678"),
                           red=True)
        _, problems = checked({"title": "T", "from": "Hats On 2A, ISBN 0194402048", "cards": [{"word": "cat"}]})
        self.assertEqual(cartridges.blocking(problems), [], "the book's number on the From line")

    def test_separators_and_notes_cannot_hide_in_a_field(self):
        self.assertEqual(checked({"title": "S", "cards": [{"word": "a\tb"}]})[0]["cards"][0]["word"], "a b", "a tab in a field is a space")
        for data in ({"cards": [{"word": "a | b"}]}, {"cards": [{"word": "a ｜ b"}]}, {"cards": [{"word": "NOTE: hi"}]}):
            _, problems = checked({"title": "S", **data})
            self.assertIn("separator_in_field", [p["kind"] for p in problems], data)
        # 7 Nov re-review: a semicolon inside one of several answers was told it held "| or a tab".
        for data in ({"questions": [{"q": "Q?", "answer": "a", "wrong": ["b; c"]}]},
                     {"sentences": [{"text": "I like ___.", "fills": ["apples；pears", "grapes"]}]}):
            _, problems = checked({"title": "S", **data})
            self.assertEqual([(p["kind"], p["level"]) for p in problems if p["kind"] in ("semicolon_in_list", "separator_in_field")],
                             [("semicolon_in_list", "red")], data)
        self.assertIn("semicolon_in_list", cartridges.RED)
        _, problems = checked({"title": "S", "cards": [{"word": "a; b", "meaning": "甲；乙"}], "sentences": [{"text": "Stop; look."}]})
        self.assertEqual(cartridges.blocking(problems), [], "a semicolon is only a question inside a list of answers")

    def test_the_sample_has_nothing_that_blocks_a_save(self):
        result = cartridges.read_text(SAMPLE)
        self.assertEqual(cartridges.blocking(cartridges.checks(result["cartridges"][0], result["found"][0])), [])

    def test_the_byte_cap(self):
        big = {"title": "Big", "cards": [{"word": "w" * 60, "meaning": "m" * 120} for _ in range(200)],
               "sentences": [{"text": "s" * 200} for _ in range(100)]}
        _, problems = checked(big)
        self.assertIn(("title", 0, "too_big"), kinds(problems))
        data, digest = cartridges.canonical_json(cartridges.normalise({"title": "Small"}))
        self.assertEqual(digest, __import__("hashlib").sha256(data).hexdigest())
        self.assertEqual(data, cartridges.canonical_json(cartridges.normalise({"title": "Small"}))[0], "the same bytes every time")


class TextTests(unittest.TestCase):
    def test_the_text_round_trips(self):
        cart = cartridges.read_text(SAMPLE)["cartridges"][0]
        again = cartridges.read_text(cartridges.to_text(cart))["cartridges"][0]
        self.assertEqual(again, cart)
        self.assertIn("Meanings in: 繁體中文", cartridges.to_text(cart), "languages are written back by name")
        grouped = cartridges.normalise({"title": "S", "sentences": [{"text": "A ___.", "fills": ["x, y", "z"], "group": "Songs"}],
                                        "questions": [{"q": "Q?", "answer": "a", "wrong": ["b, c", "d"]}, {"q": "Open?", "answer": "yes", "wrong": []}]})
        self.assertEqual(cartridges.read_text(cartridges.to_text(grouped))["cartridges"][0], grouped,
                         "groups, commas inside fills or wrong answers, and a question without wrong answers survive")

    def test_words_that_look_like_markers_or_headers_survive(self):
        cart = cartridges.normalise({"title": "Tricky", "cards": [{"word": w} for w in
                                     ("END", "end", "quiz", "QUIZ", "Words", "cat", "Title: Two", "GAME CARTRIDGE", "句型")],
                                     "sentences": [{"text": "QUESTIONS"}, {"text": "END CARTRIDGE"}]})
        again = cartridges.read_text(cartridges.to_text(cart))
        self.assertEqual(len(again["cartridges"]), 1)
        self.assertEqual(again["cartridges"][0], cart)

    def test_games_never_receive_the_private_note(self):
        cart = cartridges.read_text(SAMPLE)["cartridges"][0]
        game = cartridges.for_games(cart)
        self.assertNotIn("from", game)
        self.assertNotIn("ages", game)
        self.assertEqual(set(game), {"format", "title", "taught_in", "meanings_in", "groups", "cards", "sentences", "questions"})


class EverydayWordTests(unittest.TestCase):
    def test_yes_no_answers_are_not_new_words_but_new_vocabulary_is(self):
        cart = cartridges.normalise({"title": "Farm", "cards": [{"word": "cow"}, {"word": "pig"}], "questions": [
            {"q": "Is it a cow?", "answer": "Yes, it is.", "wrong": ["No, it isn’t."]},
            {"q": "Which one says oink?", "answer": "pig", "wrong": ["cow", "hamster"]}]})
        found = {(p["index"], p["detail"]) for p in cartridges.checks(cart) if p["kind"] == "new_words"}
        self.assertEqual(found, {(1, "hamster")}, "everyday words are known; hamster is new")


class SummaryTests(unittest.TestCase):
    def test_the_summary_counts_words_with_a_picture_a_meaning_and_both(self):
        cart = cartridges.normalise({"title": "Pets", "cards": [
            {"word": "cat", "meaning": "貓", "emoji": "🐱"}, {"word": "dog", "meaning": "", "emoji": "🐶"},
            {"word": "fish", "meaning": "魚", "emoji": ""}, {"word": "bird", "meaning": "", "emoji": ""}],
            "sentences": [{"text": "I have a ___.", "fills": ["cat"]}, {"text": "Hello."}]})
        counts = cartridges.summary(cart)
        self.assertEqual((counts["cards"], counts["cards_with_emoji"], counts["cards_with_meaning"], counts["cards_with_both"]), (4, 2, 2, 1))
        self.assertEqual((counts["sentences"], counts["gap_sentences"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
