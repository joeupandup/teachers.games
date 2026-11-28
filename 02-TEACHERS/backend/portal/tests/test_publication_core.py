"""PB-9 and PB-10, producer filesystem and ordering on private SQLite fixtures."""
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests import test_security_gauntlet_w2d_authz as authz


def stub_catalogue(db, selected, removals, previous, now, *, allow_rotation=True):
    from app.services.publication.producer import ROLES

    docs = {role: [{"entries": []}] for role in ROLES}
    docs["games"] = [{"records": [{"game_id": row["game_id"], "release": {"release_digest": row["release_digest"]}}
                                 for row in selected.values()]}]
    docs["withdrawn"] = [{"entries": [{"game_id": key, "withdrawn_on": day} for key, day in removals.items()]}]
    docs["lesson-shelves"] = [{"shelves": []}]
    return docs, {}


class PublicationCoreTests(authz._AuthzApp):
    def setUp(self):
        super().setUp()
        from app import config
        from app.services.publication.files import Paths
        from app.services.publication.producer import Publisher
        from app.services.publication.signing import Keyring
        from app.services.security import utcnow

        target = self.enterContext(TemporaryDirectory())
        self.paths = Paths.from_settings({name: Path(target) / name for name in ("public", "private", "control")},
                                         config.STORAGE)
        self.keyring = Keyring({"test": bytes(range(32))}, "test")
        self.now = utcnow()
        self.publisher = Publisher(self.paths, self.keyring, stub_catalogue,
                                   checkpoint=lambda record, **kw: record,
                                   additions=True, clock=lambda: self.now)

    def test_pb9_signed_pointer_and_idempotent_tick(self):
        from app.services.publication.producer import _current

        self.assertEqual(self.publisher.run(), "published")
        first, docs = _current(self.paths, self.keyring)
        self.assertEqual(first["counts"]["listed"], 0)
        self.now += timedelta(minutes=1)
        self.assertEqual(self.publisher.run(), "unchanged")
        self.assertEqual(_current(self.paths, self.keyring), (first, docs))
        self.now += timedelta(minutes=15)
        self.assertEqual(self.publisher.run(), "published")
        second, _ = _current(self.paths, self.keyring)
        self.assertEqual(second["kind"], "heartbeat")
        self.assertEqual(second["files"], first["files"])

    def test_pb10_bad_readback_leaves_pointer_off_and_reserves_generation(self):
        from app.services.publication.producer import _current

        def rejected(record, **kw):
            state = json.loads((self.paths.private / "state/latest.json").read_bytes())
            self.assertEqual(state["generation"], 1)
            self.assertFalse((self.paths.public / "catalogue/v4/current.json").exists())
            return b"tampered"

        self.publisher.checkpoint = rejected
        self.assertEqual(self.publisher.run(), "checkpoint-rejected")
        self.publisher.checkpoint = lambda record, **kw: record
        self.assertEqual(self.publisher.run(), "published")
        manifest, _ = _current(self.paths, self.keyring)
        self.assertEqual(manifest["generation"], 2)

    def test_pb10_busy_run_lock_and_disjoint_root_guard(self):
        from app.services.publication.files import Paths, PublicationError
        from app.services.publication.locks import LockBusy, file_lock

        self.paths.prepare()
        with file_lock(self.paths.control / "publisher.run.lock", 0):
            with self.assertRaises(LockBusy):
                self.publisher.run()
        with self.assertRaises(PublicationError):
            Paths.from_settings({"public": self.paths.public, "private": self.paths.public / "nested",
                                 "control": self.paths.control}, self.paths.private)
