"""Voice off and late stand-in binding through the real pairing routes."""
import base64
import json
import unittest
import zlib
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tests import test_security_remediation as fixtures

ORIGIN = "https://classboardgames.com"
RECORDS = "/api/community/lesson-records"
PHONE = "/api/v1/pairings/"
BOARD = "/api/public/v1/pairings"
BODY = "LESSON\nTitle: Orchard words\nWORDS\napple\npear\nplum\nEND LESSON"


class LessonVoiceDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SecurityRemediationTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        from app.services.lesson_seals import PureSigningKey

        self.fixture.app.config.update(
            LESSON_BOARD_LIVE=True, LESSON_VOICE="off",
            LESSON_SIGNER=("voice-fixture", PureSigningKey(bytes(range(32)))),
        )
        self.phone = self.fixture.owner
        self.board = self.fixture.app.test_client()

    def _board(self, suffix, body):
        return self.board.post(BOARD + suffix, data=json.dumps(body), content_type="text/plain;charset=UTF-8",
                               headers={"Origin": ORIGIN})

    def _phone(self, suffix, body):
        return self.phone.post(PHONE + suffix, json=body, headers={"X-CSRF-Token": self.fixture.csrf(self.phone)})

    def _send(self):
        saved = self.fixture.post(self.phone, RECORDS, {"source": "teacher-notes", "text": BODY})
        self.assertEqual(saved.status_code, 201, saved.get_data(as_text=True))
        self.lesson = saved.json
        pair = self._board("", {}).json
        claim = self._phone("claim", {"code": pair["code"]}).json["claim"]
        self.assertEqual(self._phone("send", {"claim": claim, "lessons": [saved.json["public_id"]],
                                             "playlists": []}).status_code, 204)
        return {"pair": pair["pair"]}

    def test_off_saves_and_sends_without_preparing_a_pack(self):
        pair = self._send()
        item = self._board("/poll", pair).json["lessons"][0]
        self.assertIsNone(item["pack"])
        self.assertNotIn("voice", item["lesson"]["share"])
        body = {"id": self.lesson["public_id"]}
        csrf = {"X-CSRF-Token": self.fixture.csrf(self.phone)}
        downloaded = self.phone.post(RECORDS + "/file", json=body, headers=csrf)
        self.assertEqual(downloaded.status_code, 200)
        self.assertNotIn("voice", json.loads(downloaded.data)["share"])
        linked = self.phone.post(RECORDS + "/link", json=body, headers=csrf)
        self.assertEqual(linked.status_code, 200)
        kind, encoded, _ = linked.json["link"].split("#lesson=")[1].split(".")
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        if kind == "z":
            payload = zlib.decompress(payload, wbits=-zlib.MAX_WBITS)
        self.assertNotIn("voice", json.loads(payload)["share"])
        with self.fixture.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lesson_voice_jobs").fetchone()[0], 0)
            raw = db.execute("SELECT content_json FROM game_cartridge_versions").fetchone()[0]
            self.assertEqual(json.loads(raw)["meta"]["voice"], {"state": "off"})

    def test_synthetic_pack_is_resealed_for_its_live_pairing(self):
        from app.services.lesson_records import format
        from app.services.lesson_voice import worker

        app = self.fixture.app
        app.testing = True
        app.config["LESSON_VOICE"] = "stand-in"
        engine = worker.provider("stand-in", testing=True)
        app.extensions["lesson_voice_stand_in"] = engine
        pair = self._send()
        initial = self._board("/poll", pair).json["lessons"][0]
        self.assertIsNone(initial["pack"])
        with app.app_context():
            self.assertTrue(worker.prepare_next(engine, lock_path=Path(self.fixture.tmp.name) / "voice.lock"))
        late = self._board("/poll", pair).json["lessons"][0]
        self.assertEqual(format.lesson_key(initial["lesson"]), format.lesson_key(late["lesson"]))
        self.assertEqual(initial["lesson"]["share"]["id"], late["lesson"]["share"]["id"])
        self.assertNotEqual(initial["lesson"]["seal"]["sig"], late["lesson"]["seal"]["sig"])
        digest = late["pack"]["sha256"]
        self.assertEqual(late["lesson"]["share"]["voice"], {"pack": digest, "bytes": late["pack"]["bytes"]})
        fetched = self._board("/pack", {**pair, "sha256": digest})
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(len(fetched.data), late["pack"]["bytes"])
        self.assertEqual(sha256(fetched.data).hexdigest(), digest)
        from app.services import lesson_board
        with self.fixture.db() as db:
            stored = db.execute("SELECT delivery FROM lesson_pairings WHERE pair_hash=?",
                                (lesson_board.digest(pair["pair"]),)).fetchone()[0]
            tampered = json.loads(stored)
            tampered["lessons"][0]["lesson"]["share"]["voice"]["bytes"] += 1
            db.execute("UPDATE lesson_pairings SET delivery=? WHERE pair_hash=?",
                       (json.dumps(tampered), lesson_board.digest(pair["pair"])))
        self.assertEqual(self._board("/pack", {**pair, "sha256": digest}).status_code, 404)
        with self.fixture.db() as db:
            forged = json.loads(stored)
            seal = forged["lessons"][0]["lesson"]["seal"]
            seal["sig"] = ("A" if seal["sig"][0] != "A" else "B") + seal["sig"][1:]
            db.execute("UPDATE lesson_pairings SET delivery=? WHERE pair_hash=?",
                       (json.dumps(forged), lesson_board.digest(pair["pair"])))
        self.assertEqual(self._board("/pack", {**pair, "sha256": digest}).status_code, 404)
        with self.fixture.db() as db:
            db.execute("UPDATE lesson_pairings SET delivery=? WHERE pair_hash=?",
                       (stored, lesson_board.digest(pair["pair"])))
        app.config["LESSON_VOICE"] = "off"
        next_window = lesson_board.utcnow() + timedelta(seconds=61)
        with patch.object(lesson_board, "utcnow", return_value=next_window):
            silent = self._board("/poll", pair).json["lessons"][0]
        self.assertEqual(silent, initial)
        self.assertEqual(self._board("/pack", {**pair, "sha256": digest}).status_code, 404)
        app.config["LESSON_VOICE"] = "stand-in"
        self.assertEqual(self._board("/pack", {**pair, "sha256": "f" * 64}).status_code, 404)
        another = self._board("", {}).json
        self.assertEqual(self._phone("claim", {"code": another["code"]}).status_code, 200)
        self.assertEqual(self._board("/pack", {"pair": another["pair"], "sha256": digest}).status_code, 404)
        with self.fixture.db() as db:
            db.execute("DELETE FROM lesson_voice_grants")
        with patch.object(lesson_board, "utcnow", return_value=next_window + timedelta(seconds=61)):
            self.assertEqual(self._board("/poll", pair).json["lessons"][0], initial)
        self.assertEqual(self._board("/pack", {**pair, "sha256": digest}).status_code, 404)
        self.assertEqual(self._board("/end", pair).status_code, 204)
        self.assertEqual(self._board("/pack", {**pair, "sha256": digest}).status_code, 404)
        archived = self.fixture.post(self.phone, RECORDS + "/archive", {
            "id": self.lesson["public_id"], "revision": self.lesson["revision"],
        })
        self.assertEqual(archived.status_code, 200)
        removed = self.fixture.post(self.phone, RECORDS + "/delete", {
            "id": self.lesson["public_id"], "revision": archived.json["revision"],
        })
        self.assertEqual(removed.status_code, 200)
        with self.fixture.db() as db:
            for table in ("lesson_voice_grants", "lesson_voice_packs", "lesson_voice_clips"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
