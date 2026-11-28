"""Lessons v1.4 FM3 reasons and playable shape checks."""
from copy import deepcopy
import unittest

from app.services.lesson_records import check, format, text, upgrade
from app.vendor.lesson_text_reader import lesson_text_reader


def word_lesson():
    return {**text.blank(), "title": "Garden practice", "cards": [
        {"word": "apple", "meaning": "", "group": ""},
    ]}


class PlayableShapeTests(unittest.TestCase):
    def test_exact_refusal_reasons_and_consumer_ids(self):
        sample = word_lesson()
        def result(lesson):
            return check.refusal(check.checks(lesson, view="gameView"))

        self.assertIsNone(result(sample))
        for lesson, reason in (
            ({**sample, "format": "new-format"}, "format"),
            ({**sample, "requires": ["future-mode"]}, "format"),
            ({**sample, "requires": "not a list"}, "unreadable"),
            ({**sample, "cards": [], "taught_in": "unavailable"}, "unreadable"),
            ({**sample, "cards": []}, "cannot-start"),
            ({**sample, "title": "p" * 121}, "too-big"),
            ({**sample, "ready": "starter.quiz.things"}, "unreadable"),
            ({**sample, "groups": ["Fruit", "Ｆruit"]}, "unreadable"),
        ):
            with self.subTest(reason=reason, lesson=lesson):
                self.assertEqual(result(lesson), {"reason": reason})

        for field, value, kind in (("key", "coat", "key-not-in-text"),
                                   ("tiles", ["green", "coat"], "tiles")):
            lesson = {**sample, "prompts": [{"items": [{"text": "green apple", field: value}]}]}
            self.assertIn(kind, {mark["id"] for mark in check.checks(lesson)})
            self.assertEqual(result(lesson), {"reason": "unreadable"})

        red_lesson = deepcopy(sample)
        red_lesson["cards"][0].update(word="https://example.org", meaning="author@example.invalid")
        self.assertEqual(result(red_lesson), {"reason": "checks", "red": ["email", "link"]})

    def test_conditional_prompt_limit_is_checked_before_schema_patterns(self):
        lesson = word_lesson()
        lesson["prompts"] = [
            {"items": [{"text": "<x"}] * 51},
            *({"items": [{"text": "What is the plant?"}]} for _ in range(3)),
        ]
        with self.assertRaises(format.LessonFormatError) as raised:
            format.validate(lesson, "gameView")
        self.assertEqual((raised.exception.reason, raised.exception.path),
                         ("too-big", ("prompts", 0, "items")))

    def test_legacy_ready_made_claim_is_unreadable(self):
        for field in ({"ready": "starter.standard.questions"}, {"share": {"id": "starter.standard.questions"}}):
            with self.subTest(field=field), self.assertRaises(format.LessonFormatError) as raised:
                upgrade.upgrade({"format": "cbg-lesson-chip/1", **field})
            self.assertEqual(raised.exception.reason, "unreadable")
            self.assertEqual(raised.exception.rule, "claims-ready-made")

    def test_book_source_survives_the_reader_note_cap_and_keeps_the_candidate_scope(self):
        body = "LESSON\nTitle: Garden practice\nWORDS\napple\nEND LESSON\n"
        capped = body.replace("WORDS", "NOTE: Teacher reminder\n" * lesson_text_reader.MAX_NOTES
                              + "NOTE: Retold from the page in new words.\nWORDS")
        second = body.replace("Garden practice", "Other practice")
        result = check.inspect(capped + second, {"source": "teacher-notes"})
        self.assertEqual([candidate["source"] for candidate in result["candidates"]],
                         ["book-rewritten", "teacher-notes"])
        self.assertEqual(result["reader"]["notesLeftOut"], 1)
        self.assertEqual(check.inspect(body.replace("WORDS", "From: Workbook, page 3\nWORDS"),
                                       {"source": "teacher-notes"})["source"], "book-rewritten")
        self.assertEqual(check.inspect(body.replace("apple", "From: here"),
                                       {"source": "teacher-notes"})["source"], "teacher-notes")
