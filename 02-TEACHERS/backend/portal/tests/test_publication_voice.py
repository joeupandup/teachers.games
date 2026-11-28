"""IC 23.7 refusals, inline removal, and superseded-pack retention."""
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import demo_publish_locally as demo
from tests.test_security_gauntlet_w2d_authz import _AuthzApp


class PublicationVoiceTests(_AuthzApp):
    def setUp(self):
        super().setUp()
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.public = self.scratch / "public"
        self.enterContext(demo.fixture_lesson_signer(self.scratch))
        self.publisher, self.clock, _, _ = demo.setup(self, self.public, self.scratch)

    def _path(self, pack):
        return self.public / "v" / "1" / (pack["sha256"] + ".json")

    def _shelf(self):
        from app.services.publication.producer import _current

        _, docs = _current(self.publisher.paths, self.publisher.signer)
        ref, = {entry["lesson"]["path"] for shelf in docs["lesson-shelves"][0]["shelves"]
                for entry in shelf["entries"] if "lesson" in entry}
        path = self.public / "catalogue" / "v4" / ref
        return path, json.loads(path.read_bytes())

    def test_pb20_private_source_and_author_grants_are_refused(self):
        from app.db import get_db
        from app.services.publication.voice_packs import ShelfPacks

        private = demo.reviewed_lesson(self, source="book-rewritten", review=False)
        lesson, private_pack = demo.prepare_voice(self, private, self.scratch)
        reviewed = demo.reviewed_lesson(self)
        _, author_pack = demo.prepare_voice(self, reviewed, self.scratch, grant=False)
        with get_db() as db:
            self.assertIsNone(ShelfPacks(self.clock[0]).binding(db, private, lesson))
        self.assertEqual(self.publisher.run(), "published")
        _, sealed = self._shelf()
        self.assertNotIn("voice", sealed["share"])
        self.assertFalse(self._path(private_pack).exists())
        self.assertFalse(self._path(author_pack).exists())

    def test_pb20_quarantine_beats_unexpired_seal_and_moves_bytes_inline(self):
        from app.db import get_db

        row = demo.reviewed_lesson(self)
        _, pack = demo.prepare_voice(self, row, self.scratch)
        self.assertEqual(self.publisher.run(), "published")
        shelf, sealed = self._shelf()
        with get_db() as db:
            public_id = db.execute("SELECT public_id FROM lesson_library WHERE lesson_id=?", (row["id"],)).fetchone()[0]
        response = self.admin.post("/api/admin/lesson-reviews/action", json={
            "public_id": public_id, "action": "quarantine", "reason": "Synthetic quarantine receipt",
        }, headers={"X-CSRF-Token": self._csrf(self.admin)})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertNotIn("X-CBG-Withdrawal", response.headers)
        self.assertFalse(shelf.exists())
        self.assertFalse(self._path(pack).exists())
        self.assertTrue(list((self.publisher.paths.private / "withdrawn").glob("move-*/v/1/*.json")))
        self.clock[0] += timedelta(minutes=2)
        self.assertEqual(self.publisher.run(), "published")
        self.assertFalse(list((self.publisher.paths.private / "withdrawn").glob("move-*/v/1/*.json")))
        with get_db() as db:
            self.assertTrue(db.execute("SELECT 1 FROM lesson_revocations WHERE kind='share' AND target_id=?",
                                       (sealed["share"]["id"],)).fetchone())

    def test_pb21_a_valid_older_export_loads_a_superseded_pack_until_its_expiry(self):
        from app.db import get_db
        from app.services.lesson_seals import PureSigningKey, seal_message
        from app.services.publication_inventory import digest
        from app.services.security import parse_iso
        from app.vendor.pure25519.eddsa import verify
        import base64

        row = demo.reviewed_lesson(self)
        _, pack = demo.prepare_voice(self, row, self.scratch)
        self.assertEqual(self.publisher.run(), "published")
        _, old = self._shelf()
        sig = base64.urlsafe_b64decode(old["seal"]["sig"] + "==")
        verify(PureSigningKey(demo.LESSON_SEED).public_key_bytes, sig, seal_message(old))
        self.assertEqual(old["share"]["voice"], {"pack": pack["sha256"], "bytes": pack["size_bytes"]})
        # Withdraw the current voice grant, leaving the already-issued share live.
        with get_db() as db:
            db.execute("DELETE FROM lesson_voice_grants WHERE cartridge_id=? AND audience='public'", (row["id"],))
        self.clock[0] += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "published")
        _, new = self._shelf()
        self.assertNotIn("voice", new["share"])
        expiry = parse_iso(old["seal"]["expires"])
        self.clock[0] = expiry - timedelta(seconds=1)
        self.publisher.run()
        self.assertEqual(digest(self._path(pack).read_bytes()), old["share"]["voice"]["pack"])
        self.clock[0] = expiry
        self.publisher.run()
        self.assertFalse(self._path(pack).exists())
