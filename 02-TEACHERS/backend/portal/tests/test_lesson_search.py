"""Phase 4 fixtures. Rename into the portal runner when the phase starts."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from app.lesson_library_schema import create_moderation_tables
from app.lesson_sharing_schema import create_sharing_tables
from app.migrations import _m021_game_cartridges, _m023_lesson_records
from app.services import lesson_sharing as shares
from app.services.cartridge_store import CartridgeError
from app.services.lesson_library import board_search, engine, generation, schema, search, zero_results
from app.services.lesson_records import drafts, format, store

ROOT = Path(__file__).resolve().parents[4]
PROTOTYPE = ROOT / "02-TEACHERS/documentation/lesson-library-design-v1.2/evidence/prototype-v1.2"
AS_OF = date(2026, 11, 21)
STAMP = "2026-11-21T23:00:00Z"
PUBLIC = "lesson-" + "b" * 32
PRIVATE = "a" * 32
PENDING = "lesson-" + "c" * 32
PUBLIC_SHARE = "tg." + "a" * 22
SAMPLE = """LESSON
Title: Garden animals
WORDS
apple
bear
cat
dog
elephant
frog
END LESSON
"""


class SearchFixture(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE users (id INTEGER PRIMARY KEY,status TEXT);
            CREATE TABLE sessions (id TEXT PRIMARY KEY);
            CREATE TABLE games (id INTEGER PRIMARY KEY,owner_id INTEGER,slug TEXT,
                status TEXT,creation_type TEXT,current_version INTEGER);
            CREATE TABLE game_versions (id INTEGER PRIMARY KEY,game_id INTEGER,version_number INTEGER,validation_json TEXT);
            CREATE TABLE game_carousel (game_id INTEGER);
            CREATE TABLE lesson_trust (game_version_id INTEGER PRIMARY KEY);
            INSERT INTO users VALUES(44,'active');
        """)
        _m021_game_cartridges(self.db)
        _m023_lesson_records(self.db)
        drafts.create_snapshot_table(self.db)
        create_sharing_tables(self.db)
        schema.migrate(self.db)
        create_moderation_tables(self.db)
        schema.seed_taxonomy(self.db)
        self.temp = tempfile.TemporaryDirectory(prefix="cbg-lesson-index-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.index = generation.GenerationStore(Path(self.temp.name))
        self.create_lesson(21, PRIVATE, PUBLIC, "listed", "editor", "Garden animals")
        self.create_lesson(22, "d" * 32, PENDING, "pending", "none", "Farm animals")

    def create_lesson(self, row_id, private_id, public_id, state, review, title):
        self.db.execute("""INSERT INTO game_cartridges
            (id,public_id,owner_id,title,created_at,updated_at,current_version)
            VALUES(?,?,44,?,?,?,1)""", (row_id, private_id, title, STAMP, STAMP))
        lesson = store._assemble(store.check_form({
            "text": SAMPLE.replace("Garden animals", title), "source": "teacher-notes",
        }, {"id": 44}, secret="fixture-key", saving=True), private_id, 1, STAMP, STAMP)
        data = format.canonical_bytes(lesson)
        digest = sha256(data).hexdigest()
        key = format.lesson_key(lesson)
        self.db.execute("""INSERT INTO game_cartridge_versions
            (cartridge_id,version_number,format,content_json,content_sha256,byte_size,created_by,created_at)
            VALUES(?,1,?,?,?,?,44,?)""", (row_id, format.FORMAT, data.decode(), digest, len(data), STAMP))
        self.db.execute("""INSERT INTO lesson_library
            (lesson_id,public_id,owner_id,version_number,content_sha256,lesson_key,state,review,
             board_ok,title,taught_in,meanings_in,subject,age_min,age_max,level_text,worked_classes,
             made_from,categories,confirmed_at,listed_at,updated_at)
            VALUES(?,?,44,1,?,?,?,?,1,?,'en','','english',7,9,'A1',5,'teacher-notes','[]',?,?,?)""",
            (row_id, public_id, digest, key, state, review, title, STAMP, STAMP, STAMP))
        if state == "listed":
            self.db.execute("UPDATE lesson_library SET public_share_id=? WHERE public_id=?", (PUBLIC_SHARE, public_id))
        search.mark_changed(self.db, public_id)
        return key

    def build(self):
        return search.build(self.db, store=self.index, today=AS_OF)

    def test_m24_replays_and_zero_queries_use_hmac_until_three_networks(self):
        self.assertEqual(len(schema.tables(self.db)), 16)
        schema.migrate(self.db)
        self.assertEqual(schema.seed_taxonomy(self.db), 357)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM taxonomy_terms").fetchone()[0], 2856)
        self.assertEqual(zero_results.redact("Yuting homework"), "homework")
        self.assertIsNone(zero_results.redact("Yuting email teacher@example.invalid"))
        for address in ("192.0.2.1", "192.0.2.123", "198.51.100.1"):
            self.assertFalse(zero_results.record(self.db, query="Yuting homework", address=address, key=b"fixture"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM search_zero_weekly").fetchone()[0], 0)
        self.assertTrue(zero_results.record(self.db, query="homework", address="203.0.113.1", key=b"fixture"))
        self.assertEqual(self.db.execute("SELECT query_norm,nets FROM search_zero_weekly").fetchone()[:], ("homework", 3))
        for row in self.db.execute("SELECT query_hash,net_hash FROM search_zero_seen"):
            self.assertEqual(tuple(map(len, row)), (64, 64))

    def test_withdrawal_masks_old_generation_and_rollover_replaces_whole_file(self):
        self.assertTrue(self.build())
        opened = self.index.open()
        initial = search.search(self.db, "animals", store=self.index)
        self.assertEqual([row["id"] for row in initial["results"]], [PUBLIC])
        self.assertEqual(initial["sections"]["exact"], 1)
        self.assertNotIn(PRIVATE.encode(), (self.index.directory / str(opened.sequence) / "rows.bin").read_bytes())
        self.assertIsNone(search.read_public(self.db, PRIVATE))
        self.assertNotIn("meta", search.read_public(self.db, PUBLIC)["lesson"])
        self.assertIsNone(search.read_public(self.db, PENDING))
        self.db.execute("UPDATE lesson_library SET state='withdrawn' WHERE public_id=?", (PUBLIC,))
        search.mark_changed(self.db, PUBLIC)
        self.assertEqual(search.search(self.db, "animals", store=self.index)["results"], [])
        self.assertIsNone(search.read_public(self.db, PUBLIC))
        self.assertTrue(self.build())
        rolled = self.index.open()
        self.assertGreater(rolled.sequence, opened.sequence)
        self.assertGreater(rolled.epoch, opened.epoch)
        self.assertEqual(rolled.versions, {})
        self.assertEqual(opened.versions, {PUBLIC: 1})
        self.assertIs(self.index.open(), rolled)
        self.assertFalse(self.index.publish([], sequence=opened.sequence, epoch=opened.epoch, as_of=AS_OF))
        with patch.object(generation, "_write", side_effect=OSError("fixture disk error")):
            with self.assertRaises(OSError):
                self.index.publish([], sequence=rolled.sequence + 1, epoch=rolled.epoch + 1)
        self.assertIs(self.index.open(), rolled)
        self.assertEqual(list(self.index.directory.glob(".lesson-search-*")), [])

    def test_search_filters_match_reapplied_total_and_repair_can_be_undone(self):
        self.assertTrue(self.build())
        result = search.search(self.db, "grade 3 animals", store=self.index)
        for key, options in result["filter_counts"].items():
            for option, count in options.items():
                narrowed = search.search(self.db, "grade 3 animals", filters={key: option}, store=self.index)
                self.assertEqual(count, narrowed["sections"]["exact"] + narrowed["sections"]["close"])
        for query in ("的", "?", "!!"):
            self.assertTrue(search.search(self.db, query, store=self.index)["short"])
        self.assertEqual(search.search(self.db, "wether", repair=False, store=self.index)["fixes"], [])

    def test_corrupt_current_generation_uses_verified_previous_with_current_deny_mask(self):
        self.assertTrue(self.build())
        previous = self.index.open().sequence
        self.db.execute("UPDATE lesson_library SET state='withdrawn' WHERE public_id=?", (PUBLIC,))
        search.mark_changed(self.db, PUBLIC)
        self.assertTrue(self.build())
        latest = self.index.open().sequence
        damaged = self.index.directory / str(latest) / "manifest.json"
        damaged.write_bytes(damaged.read_bytes() + b" ")
        restarted = generation.GenerationStore(self.index.directory)
        loaded = search.open_active(self.db, restarted)
        self.assertEqual(loaded.sequence, previous)
        self.assertEqual(search.search(self.db, "animals", store=restarted)["results"], [])

    def test_public_open_rechecks_book_evidence_in_the_exact_older_source(self):
        self.assertIsNotNone(search.read_public(self.db, PUBLIC))
        version = self.db.execute("SELECT id,content_json FROM game_cartridge_versions WHERE cartridge_id=21").fetchone()
        lesson = format.strict_parse(version["content_json"])
        lesson["meta"]["safety"]["checker"] = "cbg-lesson-check/1"
        stored = format.canonical_bytes(lesson)
        digest = sha256(stored).hexdigest()
        self.db.execute("UPDATE game_cartridge_versions SET content_json=?,content_sha256=? WHERE id=?",
                        (stored.decode("utf-8"), digest, version["id"]))
        self.db.execute("UPDATE lesson_library SET content_sha256=? WHERE lesson_id=21", (digest,))
        source = format.canonical_bytes({"format": drafts.FORMAT,
                                         "text": SAMPLE + "NOTE: Retold from the page.\n"})
        self.db.execute("INSERT INTO lesson_private_sources(version_id,source_json) VALUES(?,?)",
                        (version["id"], source.decode("utf-8")))
        self.assertIsNone(search.read_public(self.db, PUBLIC))
        self.assertIsNone(search.read_public(self.db, PUBLIC, for_play=True))

    def test_board_response_is_closed_and_late_share_revoke_masks_counts(self):
        from app.publication_schema import apply

        app = Flask(__name__)
        app.config["LESSON_SIGNER"] = ("fixture-key", object())
        db = self.db
        db.execute("CREATE TABLE reports (id INTEGER PRIMARY KEY)")
        apply(db)
        key = db.execute("SELECT lesson_key FROM lesson_library WHERE lesson_id=21").fetchone()[0]
        db.execute("""INSERT INTO games(id,owner_id,slug,status,creation_type,current_version)
            VALUES(8,44,'garden-quiz','published','game',1)""")
        validation = {"classboard_lesson": {"format": "cbg-lesson/1", "views": 2, "turn": True,
                                          "teams": [1], "plays": [{"view": "words", "min": 3}]}}
        db.execute("INSERT INTO game_versions VALUES(81,8,1,?)", (json.dumps(validation),))
        db.execute("INSERT INTO lesson_trust VALUES(81)")
        self.assertTrue(self.build())
        with app.app_context():
            with self.assertRaises(CartridgeError) as resting:
                board_search.serve(q="animals", ui="en", fits=None, page=1)
            self.assertEqual(resting.exception.status, 503)
            result = board_search.answer(db, q="animals", ui="en", fits="garden-quiz", page=1, store=self.index)
            [section] = result["sections"]
            [row] = section["results"]
            self.assertEqual((section["count"], row["share"], row["key"], row["native"]),
                             (1, PUBLIC_SHARE, key, True))
            self.assertEqual(row["counts"], {"words": 6})
            self.assertEqual(row["worked_in"], 5)
            payload = json.dumps(result)
            for private in ("owner_id", "credit_handle", "meta", "code", PRIVATE, PUBLIC, PENDING):
                self.assertNotIn(private, payload)
            contracts = ROOT / "03-SHARED/contracts"
            link = json.loads((contracts / "lesson-link-v4.schema.json").read_bytes())
            lesson = json.loads((contracts / "lesson-v1.4.schema.json").read_bytes())
            registry = Registry().with_resources(
                (schema["$id"], Resource.from_contents(schema)) for schema in (link, lesson)
            )
            Draft202012Validator({"$ref": link["$id"] + "#/$defs/lessonSearchAnswer"}, registry=registry).validate(result)
            shares.revoke(db, "share", PUBLIC_SHARE)
            result = board_search.answer(db, q="animals", ui="en", fits=None, page=1, store=self.index)
            self.assertEqual(result["sections"], [])
            self.assertEqual(search.search(db, "animals", store=self.index)["sections"]["exact"], 1)


class SearchReaderFixture(unittest.TestCase):
    def test_whole_requests_units_and_indexed_score(self):
        catalogue = json.loads((PROTOTYPE / "catalogue.json").read_text(encoding="utf-8"))
        lib = engine.Library(catalogue)
        lines = {
            "I'm after some food vocabulary for my Grade 4 kids": ("food", "G4"),
            "what can I use to teach jobs to grade 4": ("jobs", "G4"),
            "四年級職業單字，謝謝": ("jobs", "G4"),
        }
        for query, (topic, grade) in lines.items():
            result = lib.search(query)
            self.assertEqual(result["reading"].grades, {grade}, query)
            self.assertIn(topic, [part["value"] for part in result["reading"].primary()], query)
            self.assertFalse(result["reading"].residual, query)
        self.assertEqual(lib.search("unit seven")["reading"].align["unit"], 7)
        self.assertEqual(lib.search("第二十單元")["reading"].align["unit"], 20)
        for query in ("satay", "tangyuan"):
            self.assertFalse(lib.search(query)["fixes"])
        query = "phonics for beginners"
        precise = lib.search(query)
        lib.indexed_threshold = 0
        ranked = lib.search(query)
        self.assertEqual([row["id"] for row in precise["matches"][:3]], [row["id"] for row in ranked["matches"][:3]])

    def test_duplicate_cap_reserves_slots_for_distinct_lessons(self):
        lesson = {"id": "base", "title": "One lesson", "owner": "fixture", "owner_kind": "editor",
                  "reviewed": True, "library": {"listed": True}, "declared": {"subject": "english"},
                  "languages": {"taught_in": "en", "meanings_in": ""},
                  "content": {"cards": [{"word": "weather", "meaning": "", "group": ""}]}}
        copies = []
        for index in range(12):
            copy = deepcopy(lesson)
            copy.update(id=f"copy-{index:02}", title="Weather lesson", dup_head=2)
            copies.append(copy)
        for index, word in enumerate(("rain", "sun", "fog")):
            copy = deepcopy(lesson)
            copy.update(id=f"other-{index}", title=f"Weather lesson {index}", content={
                "cards": [{"word": word, "meaning": "", "group": ""}],
            })
            copies.append(copy)
        lib = engine.Library({"chips": copies}, max_candidates=5, indexed_threshold=0)
        result = lib.search("weather")
        self.assertEqual(result["rows"]["hydrated"], 5)
        self.assertTrue(any(row["id"].startswith("other-") for row in result["matches"]))
