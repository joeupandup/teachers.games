"""Phase 6 synthetic recipe, privacy, cache, and reservation checks."""
import hashlib
import json
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests import test_security_remediation as fixtures


def probe():
    fixture = fixtures.SecurityRemediationTests()
    fixture.setUp()
    try:
        from app.db import fetchone
        from app.services.lesson_records import check, format, store
        from app.services.lesson_voice import lines, migration, standin, worker
        from app.services.security import iso

        with fixture.db() as db:
            migration.apply(db)
        tone = worker.provider("stand-in", testing=True)
        assert worker.provider("off") is None
        assert lines.line_id("How old are you?") == "std-l-how-old-are-you-9b181d"
        assert lines.clip_key("How old are you?", "sentence") == "7da7c823e4aec48a824b"
        assert lines.normalize(["My favorite color is…", "I ___ an apple.", "Hi!", "A", "undefined"]) == [
            {"say": "My favorite color is…", "kind": "sentence"},
            {"say": "I, an apple.", "kind": "sentence"}, None, None, None,
        ]
        clip = tone.record("apple", "cue")
        assert 95 <= clip.lead_ms <= 105 and 140 <= clip.tail_ms <= 160 and clip.peak_db <= -1
        query = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                               "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate",
                               "-of", "json", "-i", "pipe:0"], input=clip.payload, capture_output=True, check=True)
        assert json.loads(query.stdout)["streams"][0] == {
            "codec_name": "mp3", "sample_rate": "24000", "channels": 1, "bit_rate": "48000",
        }
        assert lines.extract({"taught_in": "zh-TW"}) == []
        embedded = lines.standard_spoken()
        assert "How old are you?" in embedded and "My favorite color is…" in embedded

        class Receipt:
            recipe = standin.RECIPE

            def __init__(self):
                self.calls = []
                self.audio = {"cue": clip, "sentence": tone.record("Is it an apple?", "sentence")}

            def record(self, say, kind):
                self.calls.append(say)
                return self.audio[kind]

        engine = Receipt()
        lock = Path(fixture.tmp.name) / "lesson-voice.lock"
        assert not worker.prepare_next(None, lock_path=lock)
        assert not lock.exists()
        uri = "/api/community/lesson-records"
        vocab = "\n".join(["apple | privateMeaningMarker", *(f"orchard item {n}" for n in range(39))])
        first = f"LESSON\nTitle: PrivateTitleMarker\nFrom: PrivateBookMarker\nWORDS\n{vocab}\nHi\nEND LESSON"
        created = fixture.post(fixture.owner, uri, {"text": first, "source": "teacher-notes"})
        assert created.status_code == 201, created.get_json()
        saved = created.get_json()
        with patch.object(check, "_name_fields", side_effect=AssertionError("Name check at play time.")):
            preview = fixture.post(fixture.owner, uri + "/preview", {"id": saved["public_id"]})
            assert preview.status_code == 200 and preview.get_json()["lesson"]["title"] == "PrivateTitleMarker"

        def enqueue_for(public_id):
            with fixture.db() as db:
                row = fetchone(db, "SELECT * FROM game_cartridges WHERE public_id=?", (public_id,))
                lesson = store.read_version(db, row)
                worker.enqueue(db, row, lesson, None)
                worker.enqueue(db, row, lesson, engine)
                worker.enqueue(db, row, lesson, engine)
                return row["id"], row["current_version"]

        row_id, first_version = enqueue_for(saved["public_id"])
        assert not worker.prepare_next(engine, lock_path=lock, capacity=worker.RESERVATION - 1)
        assert worker.prepare_next(engine, lock_path=lock)
        assert not worker.prepare_next(engine, lock_path=lock)
        assert len(engine.calls) == 40
        assert not any(marker in " ".join(engine.calls) for marker in ("Marker", "Alice", "Hi", "creator"))
        with fixture.db() as db:
            pack = worker.granted_pack(db, row_id, first_version, "author", testing=True)
            assert pack and worker.granted_pack(db, row_id, first_version, "author") is None
            payload = bytes(pack["payload"])
            assert len(payload) == pack["size_bytes"] and hashlib.sha256(payload).hexdigest() == pack["sha256"]
            assert worker.add_test_grant(db, row_id, first_version, pack["lesson_key"], "test-preview",
                                         iso(datetime.now(timezone.utc) + timedelta(days=1)), testing=True)
            assert worker.add_test_grant(db, row_id, first_version, pack["lesson_key"], "test-pair",
                                         iso(datetime.now(timezone.utc) + timedelta(days=31)), testing=True)
            for ident, entry in json.loads(payload)["lines"].items():
                assert ident == lines.line_id(entry["say"])
                assert entry["sha256"] == hashlib.sha256(b64decode(entry["clip"], validate=True)).hexdigest()

        updated = fixture.post(fixture.owner, uri + "/save", {"id": saved["public_id"], "revision": saved["revision"],
                               "source": "teacher-notes", "text": first.replace("orchard item 37", "garden plant")
                               .replace("orchard item 38", "flower garden")})
        assert updated.status_code in (200, 201), updated.get_json()
        _, second_version = enqueue_for(saved["public_id"])
        assert worker.prepare_next(engine, lock_path=lock)
        assert engine.calls[-2:] == ["garden plant", "flower garden"] and len(engine.calls) == 42
        another = fixture.post(fixture.owner, uri, {
            "text": "LESSON\nTitle: Another lesson\nWORDS\napple\nEND LESSON",
            "source": "teacher-notes",
        })
        assert another.status_code == 201
        another_id, another_version = enqueue_for(another.get_json()["public_id"])
        assert worker.prepare_next(engine, lock_path=lock)
        assert len(engine.calls) == 42

        blocked_rows = []
        for text in (
            "LESSON\nTitle: Example questions\nQUESTIONS\nWhere is Alice Chen? | At home | Outside\nEND LESSON",
            "LESSON\nTitle: Example words\nWORDS\nCall +1 202-555-0100.\nEND LESSON",
        ):
            blocked = fixture.post(fixture.owner, uri, {"text": text, "source": "teacher-notes"})
            assert blocked.status_code == 201
            view = blocked.get_json()
            assert view["name_hold"] or any(mark["severity"] == "red" and mark["scope"] == "teacher"
                                           for mark in view["problems"])
            held_id, held_version = enqueue_for(view["public_id"])
            blocked_rows.append(held_id)
            with fixture.db() as db:
                assert fetchone(db, "SELECT state FROM lesson_voice_jobs WHERE cartridge_id=?", (held_id,)) is None
                row = fetchone(db, "SELECT * FROM game_cartridges WHERE id=?", (held_id,))
                key = format.lesson_key(store.read_version(db, row, held_version))
                # Simulate a pending job created before the current policy began.
                db.execute("""INSERT INTO lesson_voice_jobs (cartridge_id,version_number,lesson_key,recipe,
                    priority,state,queued_at,attempts,reserved_bytes)
                    VALUES (?,?,?,?,0,'waiting',?,0,0)""", (held_id, held_version, key, engine.recipe, iso()))
        assert not worker.prepare_next(engine, lock_path=lock)
        assert len(engine.calls) == 42
        with fixture.db() as db:
            for blocked_id in blocked_rows:
                job = fetchone(db, "SELECT state,reserved_bytes FROM lesson_voice_jobs WHERE cartridge_id=?", (blocked_id,))
                assert tuple(job) == ("empty", 0)
                worker.revoke_record(db, blocked_id)
            assert worker.granted_pack(db, row_id, first_version, "test-preview", testing=True)
            assert worker.granted_pack(db, row_id, second_version, "author", testing=True)
            worker.prune(db, now=datetime.now(timezone.utc) + timedelta(days=2))
            assert worker.granted_pack(db, row_id, first_version, "test-preview", testing=True) is None
            assert worker.granted_pack(db, row_id, first_version, "author", testing=True)
            worker.prune(db, now=datetime.now(timezone.utc) + timedelta(days=30, hours=1))
            assert worker.granted_pack(db, row_id, first_version, "author", testing=True) is None
            assert worker.granted_pack(db, row_id, first_version, "test-pair", testing=True)
            worker.revoke_record(db, row_id)
            assert worker.granted_pack(db, another_id, another_version, "author", testing=True)
            assert fetchone(db, "SELECT COUNT(*) AS n FROM lesson_voice_clips")["n"] == 1
            worker.revoke_record(db, another_id)
            for table in migration.TABLES:
                assert fetchone(db, f"SELECT COUNT(*) AS n FROM {table}")["n"] == 0
    finally:
        fixture.doCleanups()


class LessonVoiceWorkerTests(unittest.TestCase):
    def test_synthetic_recipe_privacy_cache_and_release(self):
        probe()


if __name__ == "__main__":
    probe()
    print("Synthetic lesson voice probe passed.")
