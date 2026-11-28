"""PB-17/PB-18 run the same isolated scripted rehearsals as the operator."""
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import drill_publication_restore as script
from tests.test_security_gauntlet_w2d_authz import _AuthzApp


class PublicationRestoreTests(_AuthzApp):
    def drill(self, name):
        with TemporaryDirectory() as scratch:
            script.CASES[name](script.Drill(self, Path(scratch), None))

    def test_pb17_rollback_gap(self):
        self.drill("b-a-b")

    def test_pb18_r1_rewrites_the_state_file(self):
        self.drill("r1")

    def test_pb18_r2_recovers_the_database(self):
        self.drill("r2")

    def test_pb18_r2_recovers_through_a_surviving_register(self):
        self.drill("r2-register")

    def test_pb18_r3_requires_import_and_publishes_a_chained_epoch(self):
        self.drill("r3")

    def test_pb18_r4_refuses_release_against_a_newer_witness(self):
        self.drill("r4")

    def test_pb18_r5_unfreezes_no_writers_because_none_are_held(self):
        self.drill("r5")

    def test_pb18_lost_origin_is_rebuilt_without_an_epoch(self):
        self.drill("lost-origin")

    def test_pb18_lost_register_merges_a_surviving_copy_without_reusing_ids(self):
        self.drill("lost-register")

    def test_pb18_false_signals_require_an_authenticated_agreement(self):
        self.drill("false-signals")

    def test_t10_merge_validates_before_mutation_and_repairs_a_torn_append(self):
        from app.services.publication import register
        from app.services.publication.files import PublicationError
        from app.services.publication_inventory import canonical

        with TemporaryDirectory() as scratch:
            drill = script.Drill(self, Path(scratch), None)
            journal = register.path(drill.paths)
            before = journal.read_bytes()
            source = Path(scratch) / "damaged.jsonl"
            source.write_bytes(canonical({"event": "checkpoint"}) + b"\n")
            with self.assertRaises(PublicationError):
                register.merge(drill.paths, source)
            self.assertEqual(journal.read_bytes(), before)
            with journal.open("ab") as output:
                output.write(b'{"time":"interrupted')
            self.assertTrue(register.reserved(drill.paths, "user", "ALICE"))
            self.assertEqual(journal.read_bytes(), before)
            self.assertEqual(len(list(journal.parent.glob("events.torn-*"))), 1)
            source.write_bytes(before + canonical({"event": "reserve", "kind": "user",
                "name": register.name_hash("user", "NewHandle"), "id": 80542, "time": drill.backup_time}) + b"\n")
            self.assertEqual(register.merge(drill.paths, source), 1)
            self.assertTrue(register.reserved(drill.paths, "user", "NEWHANDLE"))
            self.assertEqual([path.read_bytes() for path in (journal.parent / "pre-merge").glob("*")], [before])
            self.assertEqual(register.merge(drill.paths, source), 0)

    def test_t10_unchanged_listed_and_revoked_events_are_not_appended_on_heartbeat(self):
        from datetime import timedelta
        from app.db import get_db
        from app.services.lesson_sharing import revoke
        from app.services.publication import register

        with TemporaryDirectory() as scratch:
            drill = script.Drill(self, Path(scratch), None)
            with get_db() as db:
                revoke(db, "key", "l" + "f" * 20)
            drill.clock[0] += timedelta(minutes=1)
            self.assertEqual(drill.publisher.run(), "published")
            before = register.entries(drill.paths)
            drill.clock[0] += timedelta(minutes=31)
            self.assertEqual(drill.publisher.run(), "published")
            added = register.entries(drill.paths)[len(before):]
            self.assertEqual([row["event"] for row in added], ["checkpoint"])

    def test_t07_valid_higher_checkpoint_in_another_epoch_still_pauses(self):
        with TemporaryDirectory() as scratch:
            drill = script.Drill(self, Path(scratch), None)
            drill.withdraw()
            drill.rewind(public=True, register=True)
            witness = drill.paths.control / "witness-bundle.json"
            witness.write_bytes((drill.witness / "bundle.json").read_bytes())
            remote = drill.checkpoint.read()
            higher = {**remote, "generation": remote["generation"] + 1, "epoch": "a" * 32}
            drill.monitor.write(drill.signer.checkpoint(higher, remote["max_game_id"]), timeout=5)
            self.assertEqual(drill.publisher.run(), "R3")
            self.assertEqual((drill.paths.control / "hold").read_text(), "R3")
            self.assertTrue((drill.paths.control / "restore-pause").exists())
            self.assertTrue({"restore-R3", "restore-R4"} <= drill.publisher.conditions)
            self.assertEqual(drill.current()[0], drill.first)

    def test_t10_pending_signup_can_resend_after_delivery_failure(self):
        from unittest.mock import patch

        from app.db import get_db

        with TemporaryDirectory() as scratch:
            script.Drill(self, Path(scratch), None)
            fields = {"username": "MailRetry", "email": "mail-retry@example.test",
                      "password": "SecurePass!23", "password2": "SecurePass!23", "accept": "1"}
            with patch("app.services.mailer.verification_email", return_value={"ok": False}) as send:
                self._post(self.anon, "/register", fields).close()
                send.assert_called_once()
            with get_db() as db:
                self.assertEqual(db.execute("SELECT status FROM users WHERE username=?", ("MailRetry",)).fetchone()[0],
                                 "pending")
            with patch("app.services.mailer.verification_email", return_value={"ok": True}) as send:
                self._post(self.anon, "/resend-verification", {"email": fields["email"]}).close()
                send.assert_called_once()
