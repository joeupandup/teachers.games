"""D64 and D65 parity and signed-in maker acceptance for the pinned text reader."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

import test_lesson_private_sources as private_sources
from app.services.lesson_records import check
from app.vendor.lesson_text_reader import lesson_text_reader as reader
from app.vendor.rfc8785 import dumps


_PORTAL = Path(__file__).resolve().parents[1]
_VECTORS = _PORTAL.parents[2] / "03-SHARED" / "contracts" / "text-reader" / "vectors"
_PIN = {
    "lesson_text_reader.py": "6daafe184ced5919dfb28afcf3fb71e669d0a614e746a8f14b02c5eb2604303b",
    "lesson-text-data.json": "b9a95a38af9e5d8dccb1d2f64dcf16d1b6b55c28410c6313934f15c51ca079ad",
}
_BROWSER_PIN = {
    "lesson-text-reader.mjs": "9c0c8d04678c980558ec10ccdc03eb1fc1c7d878b3e3969e81ba68a37a4b0cb0",
    "lesson-text-reader.js": "86e26a0afa16acf3d8f50188877e4928dc5fb9d5848f9f49f33b900a3f3a9af0",
}
_LITERAL = {"d65-literal-title", "d65-literal-word", "d65-literal-backslash"}


class SharedLessonReaderTests(unittest.TestCase):
    def test_runtime_hashes_match_accepted_reference(self):
        runtime = Path(reader.__file__).parent
        for name, digest in _PIN.items():
            with self.subTest(name=name):
                self.assertEqual(sha256((runtime / name).read_bytes()).hexdigest(), digest)
        browser = _PORTAL / "app" / "static" / "revival" / "vendor"
        for name, digest in _BROWSER_PIN.items():
            with self.subTest(name=name):
                self.assertEqual(sha256((browser / name).read_bytes()).hexdigest(), digest)

    def test_499_reader_vectors_and_379_writer_round_trips(self):
        vectors = sorted(path for path in _VECTORS.glob("*.txt") if not path.name.startswith("._"))
        refusals = sorted(path for path in _VECTORS.glob("*.writer.json") if not path.name.startswith("._"))
        self.assertEqual(len(vectors) + len(refusals), 499)
        digest = sha256()
        round_trips = 0
        for vector in vectors:
            with self.subTest(vector=vector.name):
                source = vector.read_bytes().decode("utf-8")
                actual = check.inspect(source)["reader"]
                result = dumps(actual) + b"\n"
                self.assertEqual(result, vector.with_suffix(".expected.json").read_bytes())
                digest.update(vector.stem.encode("ascii") + b"\n" + result)
                for record, marks in zip(actual["lessons"], actual["lessonSources"]):
                    if any(mark["severity"] == "red" for mark in marks["problems"]):
                        continue
                    written = reader.to_text(record)
                    if vector.stem in _LITERAL:
                        self.assertEqual(written, source)
                    back = reader.read_text(written)
                    self.assertEqual(back["lessons"], [record])
                    self.assertFalse(any(mark["severity"] == "red" for mark in back["problems"]))
                    round_trips += 1
        for vector in refusals:
            with self.subTest(vector=vector.name):
                case = json.loads(vector.read_bytes())
                with self.assertRaises(ValueError) as raised:
                    reader.to_text(case["lesson"])
                result = {"error": str(raised.exception)}
                self.assertEqual(result, case["expected"])
                name = vector.name.removesuffix(".writer.json").encode("ascii")
                digest.update(name + b"\n" + dumps(result) + b"\n")
        self.assertEqual(round_trips, 379)
        self.assertEqual(digest.hexdigest(), "24cc2cd5b705027be840bc1e003f56be73def8b172be4a761c0d6a00e8ed55a3")


class SharedLessonMakerTests(unittest.TestCase):
    setUp = private_sources.LessonPrivateSourceTests.setUp
    request = private_sources.LessonPrivateSourceTests.request

    def test_mixed_candidates_are_checked_selected_and_saved_separately(self):
        path = _VECTORS / "d65-mixed-lesson-diagnostics.txt"
        source = path.read_bytes().decode("utf-8").replace("\n", "\r\n")
        expected = json.loads(path.with_suffix(".expected.json").read_bytes())
        checked = self.request("/check", {"text": source}, 200)
        self.assertEqual(checked["reader"], expected)
        self.assertEqual(checked["count"], 2)
        clean, red = checked["candidates"]
        self.assertEqual([clean["start_line"], red["start_line"]], [2, 9])
        self.assertFalse(clean["draft"])
        self.assertIsInstance(clean["export_text"], str)
        self.assertTrue(red["draft"])
        self.assertIsNone(red["export_text"])
        self.assertEqual([note["line"] for note in clean["notes"]], [6])
        self.assertEqual([note["line"] for note in red["notes"]], [13])
        self.assertEqual({mark["line"] for mark in red["problems"]}, {10, 12})
        missing = self.request("", {"text": source}, 400)
        self.assertEqual(missing["problems"][0]["id"], "candidate-required")
        self.request("", {"text": source, "candidate": "2"}, 400)
        saved_red = self.request("", {"text": source, "candidate": "1"}, 201)
        saved_clean = self.request("", {"text": source, "candidate": "0"}, 201)
        self.assertTrue(saved_red["draft"])
        self.assertFalse(saved_clean["draft"])
        for saved, candidate in [(saved_red, red), (saved_clean, clean)]:
            opened = self.request("/open", {"id": saved["public_id"]}, 200)
            self.assertEqual(saved["text"], candidate["text"])
            self.assertEqual(opened["text"], candidate["text"])
            self.assertEqual(opened["export_text"], candidate["export_text"])
        self.assertEqual({mark["line"] for mark in saved_red["problems"]}, {2, 4})

    def test_canonical_downloads_reopen_with_literal_bars_and_backslashes(self):
        for name in sorted(_LITERAL):
            with self.subTest(vector=name):
                source = (_VECTORS / f"{name}.txt").read_bytes().decode("utf-8")
                checked = self.request("/check", {"text": source}, 200)
                self.assertEqual(checked["export_text"], source)
                saved = self.request("", {"text": source}, 201)
                self.assertFalse(saved["draft"])
                opened = self.request("/open", {"id": saved["public_id"]}, 200)
                self.assertEqual(opened["export_text"], source)
                reread = self.request("/check", {"text": opened["export_text"]}, 200)
                self.assertEqual(reread["lesson"], checked["lesson"])

    def test_name_clearance_cannot_be_reused_for_another_candidate(self):
        one = "LESSON\nTitle: Story time\nWORDS\nAlice in Wonderland\nEND LESSON\n"
        two = one.replace("Story time", "Book time")
        source = one + two
        checked = self.request("/check", {"text": source}, 200)
        first, second = checked["candidates"]
        self.assertTrue(first["name_dismissible"])
        self.assertTrue(second["name_dismissible"])
        self.assertNotEqual(first["name_decision"], second["name_decision"])
        proof = first["name_decision"]
        blocked = self.request("", {"text": source, "candidate": "1", "name_decision": proof}, 201)
        cleared = self.request("", {"text": source, "candidate": "0", "name_decision": proof}, 201)
        self.assertTrue(blocked["name_hold"])
        self.assertFalse(cleared["name_hold"])

    def test_invalid_example_suffix_is_ordinary_maker_text(self):
        source = "LESSON\nTitle: Contact example\nWORDS\nclassroom.invalid\nEND LESSON\n"
        checked = self.request("/check", {"text": source}, 200)
        self.assertFalse(any(mark["scope"] == "consumer" for mark in checked["problems"]))
        self.assertEqual(checked["lesson"]["cards"][0]["word"], "classroom.invalid")
