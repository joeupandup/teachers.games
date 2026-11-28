"""LS-45 regression for the pinned teacher-side rule families."""
from hashlib import sha256
import unittest

from tests import test_security_remediation as fixtures


class LessonSafetyPolicyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def test_dictionary_and_territory_sources_are_pinned(self):
        from app.services.lesson_records import teacher_lexicon

        data = teacher_lexicon._DATA
        guards = teacher_lexicon._GUARDS
        self.assertEqual(guards["dictionary"]["source"], "pyspellchecker-0.8.4-py3-none-any.whl")
        self.assertEqual(guards["territories"]["source"], "babel-2.17.0-py3-none-any.whl")
        self.assertEqual(guards["dictionary"]["gzip_sha256"], sha256((data / "teacher-english-words.txt.gz").read_bytes()).hexdigest())
        self.assertEqual(len(teacher_lexicon._wordlist()), 128112)
        self.assertIn("United Kingdom", guards["places"])
        self.assertIsNotNone(teacher_lexicon._PLACES.search("We study Niger and Timor-Leste."))

    def test_disguised_forms_set_amber_and_direct_words_keep_severity(self):
        from app.services.lesson_records import teacher_lexicon

        cases = {
            "shitake": None, "rape flowers": None, "Moby Dick": None, "retarded growth": None,
            "Niger": None, "Timor-Leste": None, "pantry": None, "pron.": None,
            "CVC words": None, "dropping dead": "amber", "sucking my": "amber", "hand jobs": "amber",
            "f.u.c.k": "amber", "phuck": "amber", "f*u*k": "amber", "f ck": "amber", "fck": "amber",
            "fúck": "amber", "f\u200bu\u200bc\u200bk": "amber", "fuck": "red", "fuck you": "red",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(teacher_lexicon.rank(value), expected)

    def test_contact_variants_leave_ordinary_phone_and_number_contexts_usable(self):
        from app.services.lesson_records import teacher_contact

        cases = {
            "Follow me on Signal: orchard_teacher9": ("contact-handle", "red"),
            "reader(at)example[dot]org": ("contact-link", "red"),
            "My page is example dot org": ("contact-link", "red"),
            "Call ⓪⑨①②③④⑤⑥⑦⑧": ("phone-number", "red"),
            "電話: 〇九一二三四五六七八": ("phone-number", "red"),
            "DM me for the answer": ("contact-request", "amber"),
            "What is your LINE ID?": None,
            "A line 12A passage.": None,
            "Read: 0, 9, 12, 34, 56, 78.": None,
            "We can discuss phone etiquette at school.": None,
            "Write 3.1415926535 as a decimal.": None,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(teacher_contact.expanded(value), expected)

    def test_name_contexts_and_neighboring_ordinary_language(self):
        from app.services.lesson_library.snorm import T2S
        from app.services.lesson_records import check, teacher_identity

        def names(value):
            return set(teacher_identity.additional_names(value, given=check._GIVEN, surnames=check._SURNAMES,
                han_given={name.translate(T2S) for name in check._HAN_GIVEN},
                han_surnames={name.translate(T2S) for name in check._HAN_SURNAMES}))

        self.assertIn("Teacher Wang", names("Teacher Wang handed out a sheet."))
        self.assertIn("Ruby", names("Ruby is absent today."))
        self.assertIn("王 宏 宇", names("王 宏 宇"))
        self.assertIn("Wang Chih-Yu", names("Wang Chih-Yu"))
        for value in ("My favorite season is summer.", "We study Niger and Timor-Leste.", "在圖書館借一本書。",
                      "讀一讀課文", "小雨在屋頂滴答響。", "冬天很冷"):
            with self.subTest(value=value):
                self.assertFalse(names(value))

    def test_teacher_contact_and_name_marks_are_applied_to_the_exact_private_revision(self):
        path = "/api/community/lesson-records"
        value = "LESSON\nTitle: Science and plants\nWORDS\norchard\nTeacher Wang\nSignal: orchard_teacher9\nEND LESSON"
        saved = self.fixture.post(self.fixture.owner, path, {"source": "teacher-notes", "text": value})
        self.assertEqual(saved.status_code, 201, saved.get_json())
        selector = {"id": saved.get_json()["public_id"]}
        opened = self.fixture.post(self.fixture.owner, path + "/open", selector).get_json()
        self.assertEqual(opened["text"], value)
        self.assertTrue(opened["name_hold"])
        self.assertIn("Teacher Wang", opened["names"])
        self.assertTrue(any(mark["id"] == "contact-handle" and mark["scope"] == "teacher" and mark["severity"] == "red"
                            and mark["path"] == ["cards", 2, "word"] for mark in opened["problems"]))
        external = self.fixture.owner.post(path + "/link", json=selector,
            headers={"X-CSRF-Token": self.fixture.csrf(self.fixture.owner)})
        self.assertEqual(external.status_code, 403)
